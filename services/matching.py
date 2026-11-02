"""Matching nama produk nota -> Kode Produk kategori.

Strategi hybrid (kandidat dikumpulkan dari banyak sumber, lalu diberi skor):
  1. Alias frasa  : nama singkat yang sudah dipetakan langsung ke kode (aliases.json).
  2. Alias token  : singkatan di-expand dulu (SNLGHT->SUNLIGHT, JRK->JERUK).
  3. Index kata   : token cocok persis ke kategori_index.json "words".
  4. Kerangka     : cocokkan kerangka konsonan (SNLGHT, JRK, NPS) -> "skeletons".
  5. Fuzzy token  : token mirip (toleran 1 huruf nyasar, mis. PAWIT~RAWIT).
  6. Fuzzy global : bandingkan ke semua 504 nama sebagai jaring terakhir.

Skor kandidat = 0.6 * coverage + 0.4 * rata-rata kemiripan token. Extra kata di
depan/belakang tidak dihitung (hanya menurunkan precision), jadi tetap cocok.

Bila skor < threshold, atau dua kandidat teratas nyaris sama (mis. WORTEL beda
kategori), kandidat dikirim ke Gemini untuk dipilih (dengan konteks kategori).
Hasil pilihan AI otomatis dipelajari sebagai alias. Bila tetap gagal -> UNKNOWN.
"""

import json
import logging
from concurrent.futures import ThreadPoolExecutor

from google import genai
from pydantic import BaseModel
from rapidfuzz import fuzz, process

from config import (
    ALIASES_JSON,
    GEMINI_API_KEY,
    GEMINI_FALLBACK_MODELS,
    GEMINI_MODEL,
    KATEGORI_INDEX_JSON,
    MATCH_ACCEPT_SCORE,
    MATCH_AI_WORKERS,
    MATCH_AMBIGUITY_MARGIN,
    MATCH_MIN_COVERAGE,
    MATCH_SHORTLIST_SIZE,
    MATCH_SHORT_TOKEN_LEN,
    MATCH_SHORT_TOKEN_SCORE,
    MATCH_TOKEN_SCORE,
)
from models import KategoriRow, MatchedItem, Receipt
from services.genai_util import make_config, thinking_rejected
from services.textmatch import match_tokens, normalize, skeleton, tokenize

logger = logging.getLogger(__name__)

_client: genai.Client | None = None


class _ShortlistChoice(BaseModel):
    kode_produk: str | None
    alasan: str | None = None


def _get_client() -> genai.Client | None:
    global _client
    if not GEMINI_API_KEY:
        return None
    if _client is None:
        _client = genai.Client(api_key=GEMINI_API_KEY)
    return _client


class KategoriStore:
    def __init__(self) -> None:
        index = json.loads(KATEGORI_INDEX_JSON.read_text(encoding="utf-8"))
        self.rows = [KategoriRow(**row) for row in index["products"]]
        self.words: dict[str, list[str]] = index.get("words", {})
        self.skeletons: dict[str, list[str]] = index.get("skeletons", {})

        self._by_kode = {row.kode_produk: row for row in self.rows}
        self._tokens_by_kode: dict[str, list[str]] = {}
        for row in self.rows:
            self._tokens_by_kode[row.kode_produk] = match_tokens(row.nama_produk)

        self._vocab = list(self.words.keys())
        self._skel_vocab = list(self.skeletons.keys())

        self._norm_names: list[str] = []
        self._norm_to_row: dict[str, KategoriRow] = {}
        self._exact_names: set[str] = set()
        for row in self.rows:
            norm = normalize(row.nama_produk)
            self._norm_names.append(norm)
            self._norm_to_row.setdefault(norm, row)
            self._exact_names.add(norm)

        self._load_aliases()

    # ------------------------------------------------------------ aliases
    def _load_aliases(self) -> None:
        if ALIASES_JSON.exists():
            self._alias_data = json.loads(ALIASES_JSON.read_text(encoding="utf-8"))
        else:
            self._alias_data = {"tokens": {}, "phrases": {}, "learned": {}}

        self.alias_tokens = {
            normalize(key): (value or "").strip()
            for key, value in self._alias_data.get("tokens", {}).items()
        }
        self.alias_phrases: dict[str, str] = {}
        for key, kode in self._alias_data.get("phrases", {}).items():
            self.alias_phrases[normalize(key)] = kode
        for key, kode in self._alias_data.get("learned", {}).items():
            self.alias_phrases.setdefault(normalize(key), kode)

    def _save_aliases(self) -> None:
        try:
            ALIASES_JSON.write_text(
                json.dumps(self._alias_data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except OSError:
            logger.warning("Gagal menulis %s", ALIASES_JSON, exc_info=True)

    def learn_alias(self, nama: str, kode: str | None) -> None:
        """Simpan pemetaan nama->kode yang baru diketahui agar scan berikutnya cepat."""
        key = normalize(nama)
        if not key or not kode or kode not in self._by_kode:
            return
        if key in self.alias_phrases or key in self._exact_names:
            return
        self._alias_data.setdefault("learned", {})[key] = kode
        self.alias_phrases[key] = kode
        self._save_aliases()

    def add_alias(self, nama: str, kode: str) -> bool:
        key = normalize(nama)
        if not key or kode not in self._by_kode:
            return False
        self._alias_data.setdefault("learned", {})[key] = kode
        self.alias_phrases[key] = kode
        self._save_aliases()
        return True

    # ------------------------------------------------------------ helpers
    def by_kode(self, kode: str) -> KategoriRow | None:
        return self._by_kode.get(kode)

    def _expand_tokens(self, tokens: list[str]) -> list[str]:
        out: list[str] = []
        for token in tokens:
            if token not in self.alias_tokens:
                out.append(token)
                continue
            expansion = self.alias_tokens[token]
            if expansion == "":
                continue
            out.extend(tokenize(expansion))
        return out

    @staticmethod
    def _token_sim(a: str, b: str) -> float:
        if a == b:
            return 100.0
        return max(fuzz.ratio(a, b), fuzz.ratio(skeleton(a), skeleton(b)))

    @staticmethod
    def _token_threshold(token: str) -> int:
        if len(token) <= MATCH_SHORT_TOKEN_LEN:
            return MATCH_SHORT_TOKEN_SCORE
        return MATCH_TOKEN_SCORE

    def _score(self, q_tokens: list[str], kode: str) -> tuple[float, float, float]:
        p_tokens = self._tokens_by_kode.get(kode, [])
        if not q_tokens or not p_tokens:
            return 0.0, 0.0, 0.0

        # Tiap token produk hanya boleh memakai SATU token query (1-ke-1),
        # supaya dua kata produk tidak "berebut" satu kata query yang sama.
        pairs = [
            (self._token_sim(pt, qt), i, j)
            for i, pt in enumerate(p_tokens)
            for j, qt in enumerate(q_tokens)
        ]
        pairs.sort(reverse=True)
        p_assigned = [0.0] * len(p_tokens)
        q_assigned = [0.0] * len(q_tokens)
        used_p: set[int] = set()
        used_q: set[int] = set()
        for sim, i, j in pairs:
            if i in used_p or j in used_q:
                continue
            used_p.add(i)
            used_q.add(j)
            p_assigned[i] = sim
            q_assigned[j] = sim

        # Skor dua arah: arah produk (semua kata produk ada di nota) dan arah
        # query (semua kata nota ada di nama produk). Yang dipakai yang tertinggi,
        # sehingga nama di nota yang KURANG LENGKAP (mis. "BOMBAY" vs "BAWANG
        # BOMBAY") tetap cocok lewat arah query.
        p_cov = sum(
            1 for s, pt in zip(p_assigned, p_tokens) if s >= self._token_threshold(pt)
        ) / len(p_tokens)
        q_cov = sum(
            1 for s, qt in zip(q_assigned, q_tokens) if s >= self._token_threshold(qt)
        ) / len(q_tokens)
        score_p = 0.6 * p_cov * 100 + 0.4 * (sum(p_assigned) / len(p_assigned))
        score_q = 0.6 * q_cov * 100 + 0.4 * (sum(q_assigned) / len(q_assigned))
        return max(score_p, score_q), p_cov, q_cov

    def _candidate_kodes(self, q_tokens: list[str], name_norm: str) -> set[str]:
        kodes: set[str] = set()
        for token in q_tokens:
            kodes.update(self.words.get(token, []))
            kodes.update(self.skeletons.get(skeleton(token), []))
            for match, _score, _ in process.extract(
                token, self._vocab, scorer=fuzz.ratio,
                limit=5, score_cutoff=MATCH_TOKEN_SCORE,
            ):
                kodes.update(self.words.get(match, []))
            skel = skeleton(token)
            for match, _score, _ in process.extract(
                skel, self._skel_vocab, scorer=fuzz.ratio,
                limit=5, score_cutoff=MATCH_TOKEN_SCORE,
            ):
                kodes.update(self.skeletons.get(match, []))

        for matched, _score, _ in process.extract(
            name_norm, self._norm_names, scorer=fuzz.WRatio, limit=MATCH_SHORTLIST_SIZE
        ):
            row = self._norm_to_row.get(matched)
            if row is not None:
                kodes.add(row.kode_produk)
        return kodes

    def choose_best(self, nama: str) -> tuple[KategoriRow | None, float, list[tuple[float, KategoriRow]]]:
        """Kembalikan (row terpilih lokal / None, skor, daftar kandidat terurut)."""
        name_norm = normalize(nama)
        direct = self.alias_phrases.get(name_norm)
        if direct and direct in self._by_kode:
            return self._by_kode[direct], 100.0, [(100.0, self._by_kode[direct])]

        q_tokens = self._expand_tokens(match_tokens(nama))
        q_sorted = sorted(q_tokens)
        scored: list[tuple[float, KategoriRow]] = []
        exact: list[tuple[float, KategoriRow]] = []
        full: list[tuple[float, KategoriRow]] = []
        for kode in self._candidate_kodes(q_tokens, name_norm):
            score, p_cov, q_cov = self._score(q_tokens, kode)
            if max(p_cov, q_cov) < MATCH_MIN_COVERAGE:
                continue
            row = self._by_kode.get(kode)
            if row is None:
                continue
            entry = (score, row)
            scored.append(entry)
            if sorted(self._tokens_by_kode[kode]) == q_sorted:
                exact.append(entry)
            elif p_cov >= 1.0 and q_cov >= 1.0:
                full.append(entry)
        scored.sort(key=lambda pair: pair[0], reverse=True)

        if not scored:
            return None, 0.0, []

        # Bertahap: pakai kandidat PALING PERSIS dulu (tak ada kata tambahan).
        # Kelonggaran "kata tambahan" hanya dipakai sebagai cadangan saat tidak
        # ada yang persis — supaya "MENDOAN" tidak tertukar dengan "TEPUNG MENDOAN".
        for tier in (exact, full):
            if not tier:
                continue
            tier.sort(key=lambda pair: pair[0], reverse=True)
            top_score, top_row = tier[0]
            margin = len(tier) < 2 or (top_score - tier[1][0]) >= MATCH_AMBIGUITY_MARGIN
            if top_score >= MATCH_ACCEPT_SCORE and margin:
                return top_row, top_score, scored

        top_score, top_row = scored[0]
        margin_ok = len(scored) < 2 or (top_score - scored[1][0]) >= MATCH_AMBIGUITY_MARGIN
        if top_score >= MATCH_ACCEPT_SCORE and margin_ok:
            return top_row, top_score, scored
        return None, top_score, scored


def _gemini_choose(nama: str, candidates: list[tuple[float, KategoriRow]]) -> str | None:
    listing = "\n".join(
        f"- {row.kode_produk} | {row.nama_produk} | {row.kategori}"
        for _score, row in candidates
    )
    prompt = (
        "Kamu mencocokkan nama produk pada nota ke daftar produk master.\n"
        f'Nama di nota: "{nama}"\n'
        f"Daftar kandidat (kode | nama | kategori):\n{listing}\n\n"
        "Perhatikan: nama di nota bisa berupa singkatan, salah eja, atau salah baca "
        "(mis. 'SNLGHT JRK NPS' = SUNLIGHT JERUK NIPIS, 'PAWIT' = RAWIT). "
        "Bila beberapa kandidat punya nama sama di kategori berbeda, pilih yang "
        "paling masuk akal. Bila tidak ada yang cocok, kembalikan null."
    )
    try:
        client = _get_client()
    except Exception:  # noqa: BLE001 - fallback ke UNKNOWN bila client gagal dibuat
        logger.warning("Gagal membuat client Gemini", exc_info=True)
        return None
    if client is None:
        return None
    last_error: Exception | None = None
    for model in [GEMINI_MODEL, *GEMINI_FALLBACK_MODELS]:
        for _try in range(2):
            try:
                response = client.models.generate_content(
                    model=model,
                    contents=prompt,
                    config=make_config(
                        temperature=0,
                        response_mime_type="application/json",
                        response_schema=_ShortlistChoice,
                    ),
                )
                parsed = response.parsed
                if isinstance(parsed, _ShortlistChoice):
                    return parsed.kode_produk
                if parsed is not None:
                    return _ShortlistChoice.model_validate(parsed).kode_produk
                return None
            except Exception as exc:  # noqa: BLE001 - coba model berikutnya
                last_error = exc
                logger.debug("Gemini %s gagal memilih kandidat", model, exc_info=True)
                if thinking_rejected(exc):
                    continue
                break
    if last_error is not None:
        logger.warning("Gemini gagal memilih kandidat: %s", str(last_error).splitlines()[0][:160])
    return None


def match_receipts(receipts: list[Receipt], store: KategoriStore) -> list[MatchedItem]:
    """Cocokkan semua item dari semua nota jadi satu daftar (baris terpisah per nota).

    Tahap 1: matching lokal untuk semua item (cepat). Tahap 2: item yang ambigu
    dipilihkan AI secara paralel (nama yang sama hanya ditanyakan sekali).
    """
    entries = [(receipt, item) for receipt in receipts for item in receipt.items]
    local = [store.choose_best(item.nama) for _receipt, item in entries]

    pending: dict[str, list] = {}
    for (_receipt, item), (row, _score, candidates) in zip(entries, local):
        if row is None and item.nama not in pending:
            pending[item.nama] = candidates[:MATCH_SHORTLIST_SIZE]

    chosen_kode: dict[str, str | None] = {}
    if pending:
        with ThreadPoolExecutor(max_workers=max(1, min(MATCH_AI_WORKERS, len(pending)))) as pool:
            futures = {nama: pool.submit(_gemini_choose, nama, cands) for nama, cands in pending.items()}
            for nama, future in futures.items():
                try:
                    chosen_kode[nama] = future.result()
                except Exception:  # noqa: BLE001 - gagal -> UNKNOWN
                    logger.warning("Pemilihan AI gagal untuk %r", nama, exc_info=True)
                    chosen_kode[nama] = None

    matched: list[MatchedItem] = []
    for (receipt, item), (row, score, candidates) in zip(entries, local):
        matched_name = row.nama_produk if row else (candidates[0][1].nama_produk if candidates else None)
        if row is None:
            kode = chosen_kode.get(item.nama)
            chosen = store.by_kode(kode) if kode else None
            if chosen is not None:
                store.learn_alias(item.nama, kode)
                row, matched_name = chosen, chosen.nama_produk
        matched.append(
            MatchedItem(
                nama_nota=item.nama,
                qty=item.qty,
                harga_satuan=item.harga_satuan,
                kode_produk=row.kode_produk if row else None,
                uom_aktual=row.base_uom_aktual if row else "none",
                matched_name=matched_name,
                score=round(score, 1),
                tanggal=receipt.tanggal,
            )
        )
    return matched


def match_items(receipt: Receipt, store: KategoriStore) -> list[MatchedItem]:
    """Kompatibilitas: cocokkan satu nota."""
    return match_receipts([receipt], store)

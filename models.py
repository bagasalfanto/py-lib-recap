from pydantic import BaseModel, Field


class ReceiptItem(BaseModel):
    nama: str = Field(description="Nama produk persis seperti tertulis di nota")
    qty: float = Field(description="Jumlah barang yang dibeli sesuai tertulis di nota")
    harga_satuan: float = Field(description="Harga per satuan dalam Rupiah (angka saja)")
    harga_total: float | None = Field(
        default=None, description="Harga total baris (qty x harga satuan) bila tertera"
    )


class Receipt(BaseModel):
    is_receipt: bool = Field(description="True bila gambar memang sebuah nota/struk belanja")
    tanggal: str = Field(description="Tanggal nota dalam format YYYY-MM-DD")
    vendor: str | None = Field(default=None, description="Nama toko/vendor bila ada")
    items: list[ReceiptItem] = Field(default_factory=list)


class KategoriRow(BaseModel):
    kode_produk: str
    nama_produk: str
    kategori: str
    uom: str
    qty_per_uom: str
    base_uom_aktual: str


class MatchedItem(BaseModel):
    nama_nota: str
    qty: float
    harga_satuan: float
    kode_produk: str | None = None
    uom_aktual: str = "none"
    matched_name: str | None = None
    score: float = 0.0
    tanggal: str = ""

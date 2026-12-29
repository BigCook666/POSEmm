"""Alta de productos y existencias iniciales desde la línea de comandos."""
from __future__ import annotations

import argparse
import os
from pathlib import Path

from pos.domain import Product
from pos.localdb import find_by_barcode, open_db, record_stock_entry, save_product


def alta_producto(conn, sku: str, barcode: str, name: str, precio_cents: int,
                  entrada: int, caja_id: str) -> Product:
    if find_by_barcode(conn, barcode) is not None:
        raise ValueError(f"Ya existe un producto con el código {barcode}")
    producto = Product(id=sku, sku=sku, barcode=barcode, name=name, price_cents=precio_cents)
    save_product(conn, producto)
    if entrada > 0:
        record_stock_entry(conn, producto, entrada, caja_id=caja_id)
    return producto


def main() -> int:
    parser = argparse.ArgumentParser(description="Alta de producto en la caja")
    parser.add_argument("--sku", required=True)
    parser.add_argument("--barcode", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--precio", required=True, help="Precio en pesos, por ejemplo 12.50")
    parser.add_argument("--entrada", type=int, default=0, help="Existencias iniciales")
    args = parser.parse_args()
    precio_cents = round(float(args.precio) * 100)
    db_path = Path.home() / "POSAbarrotes" / "caja.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = open_db(str(db_path))
    caja_id = os.environ.get("CAJA_ID", "caja-1")
    producto = alta_producto(conn, args.sku, args.barcode, args.name, precio_cents, args.entrada, caja_id)
    print(f"Producto {producto.name} dado de alta con código {producto.barcode}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

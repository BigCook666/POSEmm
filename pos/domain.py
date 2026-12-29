"""Dominio de venta: montos en centavos enteros, sin dependencias externas."""
from __future__ import annotations

from dataclasses import dataclass, field

METODOS_PAGO = frozenset({"efectivo", "tarjeta", "transferencia", "vales", "credito"})


class InvalidSaleError(Exception):
    """La venta no cumple las reglas de negocio."""


@dataclass(frozen=True)
class Product:
    id: str
    sku: str
    barcode: str
    name: str
    price_cents: int


@dataclass(frozen=True)
class SaleLine:
    product: Product
    qty: int

    def __post_init__(self) -> None:
        if not isinstance(self.qty, int) or self.qty <= 0:
            raise InvalidSaleError("La cantidad debe ser un entero mayor que cero")

    @property
    def subtotal_cents(self) -> int:
        return self.qty * self.product.price_cents


@dataclass(frozen=True)
class Payment:
    method: str
    amount_cents: int

    def __post_init__(self) -> None:
        if self.method not in METODOS_PAGO:
            raise InvalidSaleError(f"Método de pago desconocido: {self.method}")
        if not isinstance(self.amount_cents, int) or self.amount_cents <= 0:
            raise InvalidSaleError("El monto del pago debe ser mayor que cero")


@dataclass
class Sale:
    lines: list[SaleLine] = field(default_factory=list)
    payments: list[Payment] = field(default_factory=list)

    def total_cents(self) -> int:
        return sum(line.subtotal_cents for line in self.lines)

    def paid_cents(self) -> int:
        return sum(p.amount_cents for p in self.payments)

    def change_cents(self) -> int:
        """Cambio: sólo se devuelve cuando el excedente viene de efectivo."""
        if self.paid_cents() < self.total_cents():
            return 0
        non_cash = sum(p.amount_cents for p in self.payments if p.method != "efectivo")
        cash = sum(p.amount_cents for p in self.payments if p.method == "efectivo")
        due_in_cash = max(0, self.total_cents() - non_cash)
        return max(0, cash - due_in_cash)

    def applied_payments(self) -> list[Payment]:
        """Pagos que realmente se aplican a la venta: el cambio se descuenta del efectivo."""
        por_devolver = self.change_cents()
        aplicados: list[Payment | None] = list(self.payments)
        for i in reversed(range(len(aplicados))):
            if por_devolver == 0:
                break
            pago = aplicados[i]
            if pago is None or pago.method != "efectivo":
                continue
            descuento = min(pago.amount_cents, por_devolver)
            por_devolver -= descuento
            restante = pago.amount_cents - descuento
            aplicados[i] = Payment("efectivo", restante) if restante > 0 else None
        return [p for p in aplicados if p is not None]

    def validate(self) -> None:
        if not self.lines:
            raise InvalidSaleError("La venta no tiene productos")
        if not self.payments:
            raise InvalidSaleError("La venta no tiene pagos")
        if self.paid_cents() < self.total_cents():
            raise InvalidSaleError("El pago es menor que el total")

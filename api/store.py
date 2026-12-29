"""Modelo de la nube y aplicación idempotente de eventos de caja."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import JSON, Date, Engine, ForeignKey, Integer, String, create_engine, func, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship


# El día de negocio se calcula en la zona de la tienda, no en UTC.
ZONA_TIENDA = ZoneInfo("America/Mexico_City")


def dia_de_negocio(iso_utc: str) -> date:
    return datetime.fromisoformat(iso_utc).astimezone(ZONA_TIENDA).date()


class Base(DeclarativeBase):
    pass


class EventRow(Base):
    __tablename__ = "events"
    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    caja_id: Mapped[str] = mapped_column(String(64))
    seq: Mapped[int] = mapped_column(Integer)
    type: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict] = mapped_column(JSON)


class SaleRow(Base):
    __tablename__ = "sales"
    sale_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    caja_id: Mapped[str] = mapped_column(String(64))
    sale_date: Mapped[date] = mapped_column(Date, index=True)
    total_cents: Mapped[int] = mapped_column(Integer)
    payments: Mapped[list] = mapped_column(JSON)
    lines: Mapped[list["SaleLineRow"]] = relationship(cascade="all, delete-orphan")


class SaleLineRow(Base):
    __tablename__ = "sale_lines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sale_id: Mapped[str] = mapped_column(ForeignKey("sales.sale_id"))
    sku: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(200))
    qty: Mapped[int] = mapped_column(Integer)
    unit_price_cents: Mapped[int] = mapped_column(Integer)


class StockMovementRow(Base):
    __tablename__ = "stock_movements"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(64), index=True)
    sku: Mapped[str] = mapped_column(String(64), index=True)
    name: Mapped[str] = mapped_column(String(200))
    delta: Mapped[int] = mapped_column(Integer)


def normalizar_url(url: str) -> str:
    """Neon entrega URLs `postgresql://`; SQLAlchemy necesita el driver psycopg 3 explícito."""
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://"):]
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://"):]
    return url


def make_engine(url: str) -> Engine:
    url = normalizar_url(url)
    kwargs = {}
    if url.startswith("postgresql+psycopg://"):
        # El pooler de Neon usa modo transacción: no admite sentencias preparadas.
        kwargs["connect_args"] = {"prepare_threshold": None}
    engine = create_engine(url, **kwargs)
    Base.metadata.create_all(engine)
    return engine


def apply_event(session: Session, event: dict) -> bool:
    """Aplica un evento una sola vez. Devuelve False si ya existía."""
    if session.get(EventRow, event["event_id"]) is not None:
        return False
    session.add(EventRow(
        event_id=event["event_id"], caja_id=event["caja_id"], seq=event["seq"],
        type=event["type"], payload=event,
    ))
    if event["type"] == "stock_entry":
        session.add(StockMovementRow(
            event_id=event["event_id"], sku=event["sku"], name=event["name"], delta=event["qty"],
        ))
    elif event["type"] == "sale_registered":
        sale = SaleRow(
            sale_id=event["event_id"], caja_id=event["caja_id"],
            sale_date=dia_de_negocio(event["created_at"]),
            total_cents=event["total_cents"], payments=event["payments"],
        )
        for line in event["lines"]:
            sale.lines.append(SaleLineRow(
                sku=line["sku"], name=line["name"], qty=line["qty"],
                unit_price_cents=line["unit_price_cents"],
            ))
            session.add(StockMovementRow(
                event_id=event["event_id"], sku=line["sku"], name=line["name"], delta=-line["qty"],
            ))
        session.add(sale)
    session.commit()
    return True


def stock_levels(session: Session) -> list[dict]:
    rows = session.execute(
        select(StockMovementRow.sku, func.max(StockMovementRow.name), func.sum(StockMovementRow.delta))
        .group_by(StockMovementRow.sku)
    ).all()
    levels = [{"sku": sku, "name": name, "on_hand": int(total)} for sku, name, total in rows]
    return sorted(levels, key=lambda r: r["name"])


def resumen_del_dia(session: Session, day: date) -> dict:
    sales = session.scalars(select(SaleRow).where(SaleRow.sale_date == day)).all()
    por_metodo: dict[str, int] = {}
    for sale in sales:
        for p in sale.payments:
            por_metodo[p["method"]] = por_metodo.get(p["method"], 0) + p["amount_cents"]
    productos: dict[str, dict] = {}
    for sale in sales:
        for line in sale.lines:
            item = productos.setdefault(line.sku, {"sku": line.sku, "name": line.name, "qty": 0})
            item["qty"] += line.qty
    mas_vendidos = sorted(productos.values(), key=lambda r: r["qty"], reverse=True)
    return {
        "total_cents": sum(s.total_cents for s in sales),
        "ventas": len(sales),
        "por_metodo": por_metodo,
        "mas_vendidos": mas_vendidos,
    }

"""Voice-first WhatsApp business assistant starter.

AI may interpret a request, but only validated application code can write a
transaction or change stock. Monetary values and quantities use Decimal.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import hashlib
import hmac
import json
import logging
import os
from pathlib import Path
from datetime import date, datetime, time, timezone, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from openai import OpenAI
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import DateTime, ForeignKey, Numeric, String, Text, create_engine, func, select, text, update
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker

from migrations import run_migrations

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("voice-assistant")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    openai_api_key: str = ""
    openai_transcription_model: str = "gpt-4o-mini-transcribe"
    openai_interpretation_model: str = "gpt-4o-mini"
    openai_tts_model: str = "gpt-4o-mini-tts"
    openai_tts_voice: str = "alloy"
    whatsapp_access_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_verify_token: str = ""
    whatsapp_app_secret: str = ""
    whatsapp_api_version: str = ""
    admin_token: str = "change-me"
    database_url: str = "sqlite:///./assistant.db"
    app_env: str = "development"


settings = Settings()
if os.getenv("VERCEL") and settings.database_url.startswith("sqlite"):
    raise RuntimeError("Set DATABASE_URL to a persistent PostgreSQL database for Vercel")
if settings.database_url.startswith("postgres://"):
    settings.database_url = settings.database_url.replace("postgres://", "postgresql+psycopg://", 1)
elif settings.database_url.startswith("postgresql://"):
    settings.database_url = settings.database_url.replace("postgresql://", "postgresql+psycopg://", 1)
engine = create_engine(
    settings.database_url,
    connect_args={"check_same_thread": False} if settings.database_url.startswith("sqlite") else {},
)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
ai = OpenAI(api_key=settings.openai_api_key) if settings.openai_api_key else None
MAX_JOB_ATTEMPTS = 3


@asynccontextmanager
async def lifespan(_: FastAPI):
    run_migrations(engine, Base.metadata)
    stop_event = asyncio.Event()

    async def worker():
        while not stop_event.is_set():
            try:
                await asyncio.to_thread(process_pending_jobs)
            except Exception:
                log.exception("Durable job worker error")
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=5.0)
            except asyncio.TimeoutError:
                pass

    task = asyncio.create_task(worker())
    try:
        yield
    finally:
        stop_event.set()
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(title="Voice Business Assistant", version="0.2.0", lifespan=lifespan)
app.mount("/assets", StaticFiles(directory=Path(__file__).parent / "frontend" / "assets"), name="assets")
PAKISTAN_TZ = timezone(timedelta(hours=5))


class Base(DeclarativeBase):
    pass


class Shop(Base):
    __tablename__ = "shops"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    owner_wa_id: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    language: Mapped[str] = mapped_column(String(40), default="auto")
    products: Mapped[list["Product"]] = relationship(back_populates="shop", cascade="all, delete-orphan")


class Product(Base):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(primary_key=True)
    shop_id: Mapped[int] = mapped_column(ForeignKey("shops.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    aliases_json: Mapped[str] = mapped_column(Text, default="[]")
    unit: Mapped[str] = mapped_column(String(30), default="piece")
    stock: Mapped[Decimal] = mapped_column(Numeric(14, 3), default=Decimal("0"))
    sale_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    purchase_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    shop: Mapped[Shop] = relationship(back_populates="products")


class Entry(Base):
    __tablename__ = "entries"
    id: Mapped[int] = mapped_column(primary_key=True)
    shop_id: Mapped[int] = mapped_column(ForeignKey("shops.id"), index=True)
    message_id: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    kind: Mapped[str] = mapped_column(String(30))
    description: Mapped[str] = mapped_column(String(240))
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"), nullable=True)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(14, 3), nullable=True)
    unit: Mapped[str | None] = mapped_column(String(30), nullable=True)
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    stock_delta: Mapped[Decimal] = mapped_column(Numeric(14, 3), default=Decimal("0"))
    counterparty: Mapped[str | None] = mapped_column(String(120), nullable=True, index=True)
    account_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    balance_delta: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=Decimal("0.00"))
    reversed_entry_id: Mapped[int | None] = mapped_column(ForeignKey("entries.id"), nullable=True, unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)


class Pending(Base):
    __tablename__ = "pending_actions"
    id: Mapped[int] = mapped_column(primary_key=True)
    shop_id: Mapped[int] = mapped_column(ForeignKey("shops.id"), unique=True, index=True)
    transcript: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class InboundJob(Base):
    __tablename__ = "inbound_jobs"
    id: Mapped[int] = mapped_column(primary_key=True)
    message_id: Mapped[str] = mapped_column(String(160), unique=True, index=True)
    payload_json: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="pending", index=True)
    attempts: Mapped[int] = mapped_column(default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


run_migrations(engine, Base.metadata)


def db_session():
    with SessionLocal() as session:
        yield session


def admin_auth(x_admin_token: str | None = Header(default=None)):
    if not settings.admin_token or settings.admin_token == "change-me" or not hmac.compare_digest(x_admin_token or "", settings.admin_token):
        raise HTTPException(401, "Valid X-Admin-Token required. Configure ADMIN_TOKEN first.")


class ShopIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    owner_wa_id: str = Field(min_length=5, max_length=40, pattern=r"^\d{5,40}$", description="WhatsApp ID of the shopkeeper, digits only")
    language: str = "auto"


class ProductIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    aliases: list[str] = Field(default_factory=list)
    unit: str = Field(default="piece", max_length=30)
    opening_stock: Decimal = Field(default=Decimal("0"), ge=0)
    sale_price: Decimal | None = Field(default=None, ge=0)
    purchase_price: Decimal | None = Field(default=None, ge=0)


class ReverseIn(BaseModel):
    reason: str | None = Field(default=None, max_length=120)


def _queue_counts(db: Session) -> dict[str, int]:
    rows = db.execute(select(InboundJob.status, func.count(InboundJob.id)).group_by(InboundJob.status)).all()
    counts = {"pending": 0, "processing": 0, "done": 0, "failed": 0}
    for status, count in rows:
        counts[str(status)] = int(count)
    return counts


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(Path(__file__).parent / "frontend" / "index.html")


@app.get("/health")
def health():
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
            queue = _queue_counts(db)
    except Exception:
        log.exception("Database health check failed")
        return JSONResponse(status_code=503, content={"status": "degraded", "database": "unreachable"})
    return {
        "status": "ok",
        "database": "ok",
        "whatsapp_configured": bool(settings.whatsapp_access_token and settings.whatsapp_phone_number_id),
        "speech_configured": ai is not None,
        "queue": queue,
    }


@app.get("/admin/metrics", dependencies=[Depends(admin_auth)])
def admin_metrics(db: Session = Depends(db_session)):
    failed_jobs = list(
        db.scalars(
            select(InboundJob)
            .where(InboundJob.status == "failed")
            .order_by(InboundJob.updated_at.desc())
            .limit(10)
        )
    )
    return {
        "shops": int(db.scalar(select(func.count(Shop.id))) or 0),
        "products": int(db.scalar(select(func.count(Product.id))) or 0),
        "entries": int(db.scalar(select(func.count(Entry.id))) or 0),
        "queue": _queue_counts(db),
        "recent_failed_jobs": [
            {
                "message_id": job.message_id,
                "attempts": job.attempts,
                "last_error": job.last_error,
                "updated_at": job.updated_at.isoformat(),
            }
            for job in failed_jobs
        ],
    }


@app.post("/admin/shops", dependencies=[Depends(admin_auth)])
def create_shop(body: ShopIn, db: Session = Depends(db_session)):
    if db.scalar(select(Shop).where(Shop.owner_wa_id == body.owner_wa_id)):
        raise HTTPException(409, "A shop is already registered for this WhatsApp number")
    shop = Shop(name=body.name, owner_wa_id=body.owner_wa_id, language=body.language)
    db.add(shop)
    db.commit()
    db.refresh(shop)
    return {"id": shop.id, "name": shop.name, "owner_wa_id": shop.owner_wa_id}


@app.post("/admin/shops/{shop_id}/products", dependencies=[Depends(admin_auth)])
def add_product(shop_id: int, body: ProductIn, db: Session = Depends(db_session)):
    shop = db.get(Shop, shop_id)
    if not shop:
        raise HTTPException(404, "Shop not found")
    if body.opening_stock < 0 or (body.sale_price is not None and body.sale_price < 0) or (body.purchase_price is not None and body.purchase_price < 0):
        raise HTTPException(422, "Stock and prices cannot be negative")
    product = Product(shop_id=shop_id, name=body.name.strip(), aliases_json=json.dumps(body.aliases), unit=body.unit,
                      stock=body.opening_stock, sale_price=body.sale_price, purchase_price=body.purchase_price)
    db.add(product)
    db.flush()
    if body.opening_stock > 0:
        db.add(Entry(shop_id=shop_id, message_id=f"opening-stock-{product.id}", kind="opening_stock",
                     description=f"Opening stock: {product.name}", product_id=product.id, quantity=body.opening_stock,
                     unit=product.unit, amount=Decimal("0.00"), stock_delta=body.opening_stock))
    db.commit()
    db.refresh(product)
    return product_view(product)


def product_view(p: Product):
    return {"id": p.id, "name": p.name, "aliases": json.loads(p.aliases_json), "unit": p.unit,
            "stock": str(p.stock), "sale_price": str(p.sale_price) if p.sale_price is not None else None,
            "purchase_price": str(p.purchase_price) if p.purchase_price is not None else None}


@app.get("/admin/shops/{shop_id}/products", dependencies=[Depends(admin_auth)])
def list_products(shop_id: int, db: Session = Depends(db_session)):
    if not db.get(Shop, shop_id):
        raise HTTPException(404, "Shop not found")
    return [product_view(p) for p in db.scalars(select(Product).where(Product.shop_id == shop_id).order_by(Product.name))]


def entry_view(e: Entry, reversed_ids: set[int] | None = None) -> dict[str, Any]:
    return {
        "id": e.id,
        "kind": e.kind,
        "description": e.description,
        "quantity": str(e.quantity) if e.quantity is not None else None,
        "unit": e.unit,
        "amount_pkr": str(e.amount),
        "stock_delta": str(e.stock_delta),
        "counterparty": e.counterparty,
        "account_type": e.account_type,
        "balance_delta_pkr": str(e.balance_delta),
        "reversed_entry_id": e.reversed_entry_id,
        "is_reversed": e.id in (reversed_ids or set()),
        "created_at": e.created_at.isoformat(),
    }


def reverse_entry_in_db(db: Session, shop_id: int, target: Entry, message_id: str, reason: str | None = None) -> Entry:
    """Create an immutable reversal entry that negates stock, balance, and amount."""
    if target.shop_id != shop_id:
        raise HTTPException(404, "Entry not found")
    if target.kind == "reversal":
        raise HTTPException(400, "Cannot reverse a reversal entry")
    if db.scalar(select(Entry.id).where(Entry.reversed_entry_id == target.id)):
        raise HTTPException(409, "Transaction was already reversed")
    reverse_stock_delta = -Decimal(target.stock_delta or 0)
    if target.product_id is not None and reverse_stock_delta != 0:
        stmt = update(Product).where(Product.id == target.product_id, Product.shop_id == shop_id)
        if reverse_stock_delta < 0:
            needed = -reverse_stock_delta
            stmt = stmt.where(Product.stock >= needed).values(stock=Product.stock - needed)
        else:
            stmt = stmt.values(stock=Product.stock + reverse_stock_delta)
        changed = db.execute(stmt.execution_options(synchronize_session=False))
        if changed.rowcount != 1:
            raise HTTPException(409, "Cannot reverse: current stock is lower than the quantity to remove")
    suffix = f" ({reason.strip()})" if reason and reason.strip() else ""
    reversal = Entry(
        shop_id=shop_id,
        message_id=message_id,
        kind="reversal",
        description=f"Reversal #{target.id}: {target.description}{suffix}"[:240],
        product_id=target.product_id,
        quantity=-Decimal(target.quantity) if target.quantity is not None else None,
        unit=target.unit,
        unit_price=target.unit_price,
        amount=-Decimal(target.amount),
        stock_delta=reverse_stock_delta,
        counterparty=target.counterparty,
        account_type=target.account_type,
        balance_delta=-Decimal(target.balance_delta or 0),
        reversed_entry_id=target.id,
    )
    db.add(reversal)
    db.flush()
    return reversal


@app.get("/admin/shops/{shop_id}/entries", dependencies=[Depends(admin_auth)])
def list_entries(shop_id: int, limit: int = 100, db: Session = Depends(db_session)):
    if not db.get(Shop, shop_id):
        raise HTTPException(404, "Shop not found")
    rows = list(db.scalars(select(Entry).where(Entry.shop_id == shop_id).order_by(Entry.created_at.desc(), Entry.id.desc()).limit(min(max(limit, 1), 500))))
    reversed_ids = set(db.scalars(select(Entry.reversed_entry_id).where(Entry.shop_id == shop_id, Entry.reversed_entry_id.is_not(None))))
    return [entry_view(e, reversed_ids) for e in rows]


@app.post("/admin/shops/{shop_id}/entries/{entry_id}/reverse", dependencies=[Depends(admin_auth)])
def reverse_entry_endpoint(shop_id: int, entry_id: int, body: ReverseIn | None = None, db: Session = Depends(db_session)):
    if not db.get(Shop, shop_id):
        raise HTTPException(404, "Shop not found")
    target = db.get(Entry, entry_id)
    if not target or target.shop_id != shop_id:
        raise HTTPException(404, "Entry not found")
    msg_id = f"admin-reversal-{entry_id}-{int(datetime.now(timezone.utc).timestamp() * 1000)}"
    reversal = reverse_entry_in_db(db, shop_id, target, message_id=msg_id, reason=body.reason if body else None)
    db.commit()
    db.refresh(reversal)
    return entry_view(reversal)


def account_balances(db: Session, shop_id: int):
    entries = db.scalars(select(Entry).where(Entry.shop_id == shop_id, Entry.account_type.is_not(None)))
    totals: dict[tuple[str, str], Decimal] = {}
    for entry in entries:
        key = (entry.account_type or "", entry.counterparty or "")
        totals[key] = totals.get(key, Decimal("0")) + Decimal(entry.balance_delta or 0)
    return [{"counterparty": party, "type": account_type, "balance_pkr": str(amount)}
            for (account_type, party), amount in sorted(totals.items()) if amount > 0]


@app.get("/admin/shops/{shop_id}/balances", dependencies=[Depends(admin_auth)])
def list_balances(shop_id: int, db: Session = Depends(db_session)):
    if not db.get(Shop, shop_id):
        raise HTTPException(404, "Shop not found")
    return account_balances(db, shop_id)


@app.get("/admin/shops/{shop_id}/summary", dependencies=[Depends(admin_auth)])
def shop_summary(shop_id: int, db: Session = Depends(db_session)):
    shop = db.get(Shop, shop_id)
    if not shop:
        raise HTTPException(404, "Shop not found")
    local_today = datetime.now(PAKISTAN_TZ).date()
    day_start = datetime.combine(local_today, time.min, tzinfo=PAKISTAN_TZ).astimezone(timezone.utc)
    week_start = day_start - timedelta(days=6)
    entries = list(db.scalars(select(Entry).where(Entry.shop_id == shop_id, Entry.created_at >= week_start)))
    reversed_target_ids = [e.reversed_entry_id for e in entries if e.kind == "reversal" and e.reversed_entry_id is not None]
    target_kinds: dict[int, str] = {}
    if reversed_target_ids:
        for row_id, row_kind in db.execute(select(Entry.id, Entry.kind).where(Entry.id.in_(reversed_target_ids))):
            target_kinds[row_id] = row_kind
    sales_by_day: dict[str, Decimal] = {}
    today_sales = Decimal("0")
    today_expenses = Decimal("0")
    for entry in entries:
        local_day = entry.created_at.replace(tzinfo=timezone.utc).astimezone(PAKISTAN_TZ).date()
        effective_kind = target_kinds.get(entry.reversed_entry_id, entry.kind) if entry.kind == "reversal" else entry.kind
        if effective_kind == "sale":
            sales_by_day[str(local_day)] = sales_by_day.get(str(local_day), Decimal("0")) + Decimal(entry.amount)
            if local_day == local_today:
                today_sales += Decimal(entry.amount)
        if effective_kind == "expense" and local_day == local_today:
            today_expenses += Decimal(entry.amount)
    trend = [{"date": str(local_today - timedelta(days=offset)),
              "amount_pkr": str(sales_by_day.get(str(local_today - timedelta(days=offset)), Decimal("0")))}
             for offset in range(6, -1, -1)]
    balances = account_balances(db, shop_id)
    receivables = sum((Decimal(b["balance_pkr"]) for b in balances if b["type"] == "receivable"), Decimal("0"))
    payables = sum((Decimal(b["balance_pkr"]) for b in balances if b["type"] == "payable"), Decimal("0"))
    products = list(db.scalars(select(Product).where(Product.shop_id == shop_id).order_by(Product.name)))
    low_stock = [p for p in products if Decimal(p.stock) <= Decimal("5")]
    recent = list(db.scalars(select(Entry).where(Entry.shop_id == shop_id).order_by(Entry.created_at.desc()).limit(6)))
    return {"shop": {"id": shop.id, "name": shop.name, "owner_wa_id": shop.owner_wa_id, "language": shop.language},
            "metrics": {"sales_today_pkr": str(today_sales), "expenses_today_pkr": str(today_expenses),
                        "product_count": len(products), "stock_units": str(sum((Decimal(p.stock) for p in products), Decimal("0"))),
                        "low_stock_count": len(low_stock), "receivables_pkr": str(receivables), "payables_pkr": str(payables)},
            "sales_trend": trend, "low_stock_products": [product_view(p) for p in low_stock[:6]],
            "recent_entries": [{"id": e.id, "kind": e.kind, "description": e.description,
                                "quantity": str(e.quantity) if e.quantity is not None else None, "unit": e.unit,
                                "amount_pkr": str(e.amount), "counterparty": e.counterparty,
                                "created_at": e.created_at.isoformat()} for e in recent]}


@app.get("/webhook")
def verify_webhook(mode: str | None = Query(default=None, alias="hub.mode"), token: str | None = Query(default=None, alias="hub.verify_token"), challenge: str | None = Query(default=None, alias="hub.challenge")):
    if mode == "subscribe" and settings.whatsapp_verify_token and hmac.compare_digest(token or "", settings.whatsapp_verify_token):
        return int(challenge) if challenge and challenge.isdigit() else challenge or ""
    raise HTTPException(403, "Webhook verification failed")


def enqueue_inbound_message(message: dict[str, Any]) -> bool:
    message_id = str(message.get("id", ""))
    if not message_id:
        return False
    with SessionLocal() as db:
        if db.scalar(select(InboundJob.id).where(InboundJob.message_id == message_id)):
            return False
        db.add(InboundJob(message_id=message_id, payload_json=json.dumps(message), status="pending"))
        db.commit()
        return True


def process_pending_jobs(max_jobs: int = 20) -> int:
    processed = 0
    now = datetime.now(timezone.utc)
    stale_cutoff = now - timedelta(minutes=5)
    with SessionLocal() as db:
        jobs = list(
            db.scalars(
                select(InboundJob)
                .where(
                    (InboundJob.status == "pending")
                    | ((InboundJob.status == "processing") & (InboundJob.updated_at < stale_cutoff))
                )
                .order_by(InboundJob.created_at.asc(), InboundJob.id.asc())
                .limit(max_jobs)
            )
        )
        job_ids = [job.id for job in jobs]
    for job_id in job_ids:
        with SessionLocal() as db:
            job = db.get(InboundJob, job_id)
            if not job or job.status not in {"pending", "processing"}:
                continue
            job.status = "processing"
            job.attempts += 1
            job.updated_at = datetime.now(timezone.utc)
            payload_raw = job.payload_json
            attempts = job.attempts
            db.commit()
        try:
            handle_message(json.loads(payload_raw))
        except Exception as exc:
            log.exception("Failed processing queued job %s", job_id)
            with SessionLocal() as db:
                job = db.get(InboundJob, job_id)
                if job:
                    job.status = "failed" if attempts >= MAX_JOB_ATTEMPTS else "pending"
                    job.last_error = str(exc)[:1000]
                    job.updated_at = datetime.now(timezone.utc)
                    db.commit()
        else:
            with SessionLocal() as db:
                job = db.get(InboundJob, job_id)
                if job:
                    job.status = "done"
                    job.last_error = None
                    job.updated_at = datetime.now(timezone.utc)
                    db.commit()
            processed += 1
    return processed


@app.post("/webhook")
async def receive_webhook(request: Request, tasks: BackgroundTasks):
    raw = await request.body()
    if settings.whatsapp_app_secret:
        supplied = request.headers.get("X-Hub-Signature-256", "")
        expected = "sha256=" + hmac.new(settings.whatsapp_app_secret.encode(), raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(supplied, expected):
            raise HTTPException(401, "Invalid webhook signature")
    elif settings.app_env.lower() == "production":
        raise HTTPException(500, "WHATSAPP_APP_SECRET must be configured in production")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise HTTPException(400, "Invalid JSON") from exc
    enqueued = False
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            for message in value.get("messages", []):
                if enqueue_inbound_message(message):
                    enqueued = True
    if enqueued:
        tasks.add_task(process_pending_jobs)
    return {"ok": True}


def parse_action(transcript: str, catalog: list[Product]) -> dict[str, Any]:
    if ai is None:
        raise RuntimeError("OPENAI_API_KEY is not configured")
    catalog_data = [{"name": p.name, "aliases": json.loads(p.aliases_json), "unit": p.unit,
                     "sale_price_pkr": str(p.sale_price) if p.sale_price is not None else None,
                     "purchase_price_pkr": str(p.purchase_price) if p.purchase_price is not None else None} for p in catalog]
    schema = {
        "name": "business_request",
        "strict": True,
        "schema": {"type": "object", "additionalProperties": False,
            "properties": {
                "intent": {"type": "string", "enum": ["sale", "purchase", "expense", "add_product", "stock_query", "sales_query", "balance_query", "customer_payment", "supplier_payment", "reverse_last", "unknown"]},
                "language": {"type": "string"}, "item": {"type": ["string", "null"]}, "unit": {"type": ["string", "null"]},
                "quantity": {"type": ["number", "null"]}, "unit_price_pkr": {"type": ["number", "null"]},
                "total_pkr": {"type": ["number", "null"]}, "description": {"type": ["string", "null"]},
                "counterparty": {"type": ["string", "null"]}, "credit": {"type": "boolean"},
                "question": {"type": "string"}},
            "required": ["intent", "language", "item", "unit", "quantity", "unit_price_pkr", "total_pkr", "description", "counterparty", "credit", "question"]}}
    prompt = ("Interpret the shopkeeper's message. It may mix Urdu, Roman Urdu, Punjabi, Hindi, Pashto, Sindhi, Saraiki or Balochi. "
              "Return only a business intent and explicitly spoken facts. Never infer omitted quantities, prices, products or customers. "
              "For item use a catalog name or a spoken alias only; otherwise retain the spoken name. For unit, use the catalog's unit if equivalent; "
              "otherwise return the explicitly spoken unit. Use null for unknown values. "
              "sale means goods sold; purchase means goods bought into stock; expense means money spent without a stock item. "
              "add_product explicitly creates a new catalog item, optionally with opening quantity and unit price. "
              "Set credit true only when explicitly stated as unpaid/on credit; extract the customer or supplier name as counterparty. "
              "customer_payment means money received against a customer debt; supplier_payment means money paid against a supplier debt. "
              "reverse_last means undo or cancel the most recently recorded transaction. "
              "balance_query asks who owes whom or a named person's outstanding balance. "
              "stock_query, sales_query and balance_query are read-only. If intent/details are unclear, use unknown and write a short clarification question "
              "in the detected language. Amounts are PKR. Catalog: " + json.dumps(catalog_data, ensure_ascii=False))
    result = ai.chat.completions.create(model=settings.openai_interpretation_model, messages=[
        {"role": "system", "content": prompt}, {"role": "user", "content": transcript}],
        response_format={"type": "json_schema", "json_schema": schema})
    return json.loads(result.choices[0].message.content or "{}")


def localized_reply(text: str, language: str) -> str:
    if ai is None or language.lower() in {"english", "en", "auto", ""}:
        return text
    response = ai.chat.completions.create(model=settings.openai_interpretation_model, messages=[
        {"role": "system", "content": "Translate the message into the requested language. Preserve all names and numbers exactly. Return only the translation."},
        {"role": "user", "content": f"Language: {language}\nMessage: {text}"}], max_tokens=160)
    return (response.choices[0].message.content or text).strip()


def find_product(db: Session, shop_id: int, spoken_name: str | None) -> Product | None:
    if not spoken_name:
        return None
    wanted = spoken_name.strip().casefold()
    matches = []
    for p in db.scalars(select(Product).where(Product.shop_id == shop_id)):
        if wanted == p.name.casefold() or wanted in {a.casefold() for a in json.loads(p.aliases_json)}:
            matches.append(p)
    return matches[0] if len(matches) == 1 else None


def money(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        number = Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None
    return number if number >= 0 else None


def quantity(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        number = Decimal(str(value)).quantize(Decimal("0.001"))
    except (InvalidOperation, ValueError):
        return None
    return number if number > 0 else None


def handle_business_request(shop_id: int, message_id: str, transcript: str) -> tuple[str, str, bool]:
    """Apply a validated request, returning reply and language. All writes are atomic."""
    with SessionLocal() as db:
        if db.scalar(select(Entry.id).where(Entry.message_id == message_id)):
            return "This message was already recorded.", "English", False
        shop = db.get(Shop, shop_id)
        if not shop:
            raise HTTPException(404, "Shop not found")
        products = list(db.scalars(select(Product).where(Product.shop_id == shop_id)))
        action = parse_action(transcript, products)
        intent = action.get("intent", "unknown")
        language = action.get("language") or shop.language or "English"
        question = (action.get("question") or "Could you repeat that and include the item, quantity, and price?").strip()

        def clarify(text: str) -> tuple[str, str, bool]:
            pending = db.scalar(select(Pending).where(Pending.shop_id == shop_id))
            if pending:
                pending.transcript = transcript
                pending.updated_at = datetime.now(timezone.utc)
            else:
                db.add(Pending(shop_id=shop_id, transcript=transcript, updated_at=datetime.now(timezone.utc)))
            db.commit()
            return text, language, True

        if intent == "reverse_last":
            reversed_ids = select(Entry.reversed_entry_id).where(Entry.shop_id == shop_id, Entry.reversed_entry_id.is_not(None))
            latest = db.scalar(
                select(Entry)
                .where(Entry.shop_id == shop_id, Entry.kind != "reversal", Entry.id.not_in(reversed_ids))
                .order_by(Entry.created_at.desc(), Entry.id.desc())
                .limit(1)
            )
            if not latest:
                return "No recent transaction found to reverse.", language, False
            try:
                reverse_entry_in_db(db, shop_id, latest, message_id=message_id, reason="voice reversal")
            except HTTPException:
                db.rollback()
                return "Cannot reverse the last transaction because current stock is too low. Nothing was changed.", language, False
            pending = db.scalar(select(Pending).where(Pending.shop_id == shop_id))
            if pending:
                db.delete(pending)
            db.commit()
            return f"Reversed last transaction ({latest.kind}: {latest.description}, PKR {Decimal(latest.amount):,.2f}).", language, False

        if intent == "add_product":
            name = (action.get("item") or "").strip()
            if not name:
                return clarify("What is the product name?")
            if find_product(db, shop_id, name):
                return clarify(f"{name} is already in the product list. Should I add stock or check its quantity?")
            opening = quantity(action.get("quantity")) or Decimal("0.000")
            spoken_unit = (action.get("unit") or "").strip()[:30]
            if not spoken_unit:
                return clarify(f"What unit should I use for {name}, such as piece or kilogram?")
            price = money(action.get("unit_price_pkr"))
            product = Product(shop_id=shop_id, name=name[:120], aliases_json="[]", unit=spoken_unit,
                              stock=opening, sale_price=price)
            db.add(product)
            db.flush()
            if opening > 0:
                db.add(Entry(shop_id=shop_id, message_id=message_id, kind="opening_stock", description=f"Opening stock: {name}",
                             product_id=product.id, quantity=opening, unit=spoken_unit, amount=Decimal("0.00"), stock_delta=opening))
            pending = db.scalar(select(Pending).where(Pending.shop_id == shop_id))
            if pending:
                db.delete(pending)
            db.commit()
            return f"Added {name} to the product list with {opening} {spoken_unit} in stock.", language, False

        if intent == "stock_query":
            product = find_product(db, shop_id, action.get("item"))
            if product:
                return f"{product.name}: {product.stock} {product.unit} in stock.", language, False
            return clarify("Which product should I check? Please use the product name you registered.")
        if intent == "sales_query":
            today_local = datetime.now(PAKISTAN_TZ).date()
            start = datetime.combine(today_local, time.min, tzinfo=PAKISTAN_TZ).astimezone(timezone.utc)
            total = db.scalar(select(func.coalesce(func.sum(Entry.amount), 0)).where(
                Entry.shop_id == shop_id, Entry.kind == "sale", Entry.created_at >= start)) or Decimal("0")
            return f"Today's recorded sales total is PKR {Decimal(total):,.2f}.", language, False

        if intent == "balance_query":
            records = list(db.scalars(select(Entry).where(Entry.shop_id == shop_id, Entry.account_type.is_not(None))))
            wanted = (action.get("counterparty") or "").strip().casefold()
            balances: dict[tuple[str, str], Decimal] = {}
            for record in records:
                if wanted and (record.counterparty or "").casefold() != wanted:
                    continue
                key = (record.account_type or "", record.counterparty or "")
                balances[key] = balances.get(key, Decimal("0")) + Decimal(record.balance_delta or 0)
            due = [(key, value) for key, value in balances.items() if value > 0]
            if not due:
                message = f"No outstanding balance recorded for {action.get('counterparty')}." if wanted else "No customer or supplier balances are outstanding."
                return message, language, False
            lines = [f"{party} owes you PKR {amount:,.2f}." if account == "receivable" else f"You owe {party} PKR {amount:,.2f}." for (account, party), amount in due[:8]]
            return " ".join(lines), language, False

        product = find_product(db, shop_id, action.get("item")) if intent in {"sale", "purchase"} else None
        qty = quantity(action.get("quantity"))
        unit_price = money(action.get("unit_price_pkr"))
        total = money(action.get("total_pkr"))
        if intent in {"sale", "purchase"}:
            if product is None:
                return clarify(question if action.get("item") else "Which registered product is this for?")
            if qty is None:
                return clarify(question)
            spoken_unit = (action.get("unit") or "").strip().casefold()
            if spoken_unit and spoken_unit != product.unit.casefold():
                return clarify(f"{product.name} is recorded in {product.unit}, but you said {spoken_unit}. Which unit should I use?")
            if unit_price is None:
                unit_price = product.sale_price if intent == "sale" else product.purchase_price
            if unit_price is None and total is None:
                return clarify(question)
            amount = total if total is not None else (qty * unit_price).quantize(Decimal("0.01"))
            if unit_price is None:
                unit_price = (amount / qty).quantize(Decimal("0.01"))
            credit = bool(action.get("credit"))
            counterparty = (action.get("counterparty") or "").strip() or None
            if credit and not counterparty:
                return clarify("Who is the customer or supplier for this credit transaction?")
            delta = -qty if intent == "sale" else qty
            stock_change = update(Product).where(Product.id == product.id, Product.shop_id == shop_id)
            if intent == "sale":
                stock_change = stock_change.where(Product.stock >= qty).values(stock=Product.stock - qty)
            else:
                stock_change = stock_change.values(stock=Product.stock + qty)
            changed = db.execute(stock_change.execution_options(synchronize_session=False))
            if intent == "sale" and changed.rowcount != 1:
                current_stock = db.scalar(select(Product.stock).where(Product.id == product.id)) or Decimal("0")
                pending = db.scalar(select(Pending).where(Pending.shop_id == shop_id))
                if pending:
                    db.delete(pending)
                    db.commit()
                return f"Only {current_stock} {product.unit} of {product.name} are recorded. Nothing was changed. Please correct the quantity or update stock.", language, False
            entry = Entry(shop_id=shop_id, message_id=message_id, kind=intent, description=product.name,
                          product_id=product.id, quantity=qty, unit=product.unit, unit_price=unit_price,
                          amount=amount, stock_delta=delta, counterparty=counterparty if credit else None,
                          account_type=("receivable" if intent == "sale" else "payable") if credit else None,
                          balance_delta=amount if credit else Decimal("0.00"))
            db.add(entry)
            pending = db.scalar(select(Pending).where(Pending.shop_id == shop_id))
            if pending:
                db.delete(pending)
            db.commit()
            db.refresh(product)
            verb = "sold" if intent == "sale" else "purchased"
            return f"Recorded: {qty} {product.unit} {product.name} {verb} for PKR {amount:,.2f}. Stock now {product.stock} {product.unit}.", language, False

        if intent == "expense":
            amount = money(action.get("total_pkr")) or money(action.get("unit_price_pkr"))
            if amount is None:
                return clarify(question)
            description = (action.get("description") or "Business expense")[:240]
            db.add(Entry(shop_id=shop_id, message_id=message_id, kind="expense", description=description, amount=amount))
            pending = db.scalar(select(Pending).where(Pending.shop_id == shop_id))
            if pending:
                db.delete(pending)
            db.commit()
            return f"Recorded expense: PKR {amount:,.2f} for {description}.", language, False
        if intent in {"customer_payment", "supplier_payment"}:
            amount = money(action.get("total_pkr")) or money(action.get("unit_price_pkr"))
            counterparty = (action.get("counterparty") or "").strip()
            if amount is None or not counterparty:
                return clarify(question if counterparty else "Which customer or supplier made or received this payment?")
            db.scalar(select(Shop).where(Shop.id == shop_id).with_for_update())
            account_type = "receivable" if intent == "customer_payment" else "payable"
            existing = list(db.scalars(select(Entry).where(Entry.shop_id == shop_id, Entry.account_type == account_type)))
            balance = sum((Decimal(e.balance_delta or 0) for e in existing if (e.counterparty or "").casefold() == counterparty.casefold()), Decimal("0"))
            if amount > balance:
                return f"The recorded balance for {counterparty} is PKR {balance:,.2f}. Nothing was changed. Please check the amount.", language, False
            kind = "customer_payment" if account_type == "receivable" else "supplier_payment"
            db.add(Entry(shop_id=shop_id, message_id=message_id, kind=kind, description=f"Payment: {counterparty}",
                         amount=amount, counterparty=counterparty, account_type=account_type, balance_delta=-amount))
            pending = db.scalar(select(Pending).where(Pending.shop_id == shop_id))
            if pending:
                db.delete(pending)
            db.commit()
            return f"Recorded PKR {amount:,.2f} payment for {counterparty}. Remaining balance: PKR {balance - amount:,.2f}.", language, False
        return clarify(question)


def send_text(to: str, text: str):
    if not settings.whatsapp_access_token or not settings.whatsapp_phone_number_id or not settings.whatsapp_api_version:
        log.warning("WhatsApp send skipped: credentials/API version not configured")
        return
    url = f"https://graph.facebook.com/{settings.whatsapp_api_version}/{settings.whatsapp_phone_number_id}/messages"
    response = httpx.post(url, headers={"Authorization": f"Bearer {settings.whatsapp_access_token}"}, json={
        "messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": text}}, timeout=30)
    response.raise_for_status()


def send_voice(to: str, text: str):
    if ai is None or not settings.whatsapp_access_token or not settings.whatsapp_phone_number_id or not settings.whatsapp_api_version:
        raise RuntimeError("Voice reply service is not configured")
    audio = ai.audio.speech.create(model=settings.openai_tts_model, voice=settings.openai_tts_voice, input=text,
                                   instructions="Speak clearly and naturally in the language of the input. Preserve product names and numbers exactly.")
    url = f"https://graph.facebook.com/{settings.whatsapp_api_version}/"
    headers = {"Authorization": f"Bearer {settings.whatsapp_access_token}"}
    media = httpx.post(url + f"{settings.whatsapp_phone_number_id}/media", headers=headers,
        data={"messaging_product": "whatsapp"}, files={"file": ("reply.mp3", audio.content, "audio/mpeg")}, timeout=60)
    media.raise_for_status()
    message = httpx.post(url + f"{settings.whatsapp_phone_number_id}/messages", headers=headers, json={
        "messaging_product": "whatsapp", "to": to, "type": "audio", "audio": {"id": media.json()["id"]}}, timeout=30)
    message.raise_for_status()


def fetch_media(media_id: str) -> tuple[bytes, str]:
    if not settings.whatsapp_access_token or not settings.whatsapp_api_version:
        raise RuntimeError("WhatsApp access token/API version not configured")
    headers = {"Authorization": f"Bearer {settings.whatsapp_access_token}"}
    meta = httpx.get(f"https://graph.facebook.com/{settings.whatsapp_api_version}/{media_id}", headers=headers, timeout=30)
    meta.raise_for_status()
    media = httpx.get(meta.json()["url"], headers=headers, timeout=60)
    media.raise_for_status()
    return media.content, meta.json().get("mime_type", "audio/ogg")


def transcribe_audio(media_id: str) -> str:
    if ai is None:
        raise RuntimeError("Speech service is not configured")
    content, mimetype = fetch_media(media_id)
    ext = ".ogg" if "ogg" in mimetype else ".mp4" if "mp4" in mimetype else ".m4a"
    result = ai.audio.transcriptions.create(model=settings.openai_transcription_model, file=("voice" + ext, content, mimetype))
    return result.text.strip()


def handle_message(message: dict[str, Any]):
    sender = str(message.get("from", ""))
    message_id = str(message.get("id", ""))
    if not sender or not message_id:
        return
    with SessionLocal() as db:
        shop = db.scalar(select(Shop).where(Shop.owner_wa_id == sender))
        if not shop:
            return
        if db.scalar(select(Entry.id).where(Entry.message_id == message_id)):
            return
        pending = db.scalar(select(Pending).where(Pending.shop_id == shop.id))
        if pending and (datetime.now(timezone.utc) - pending.updated_at.replace(tzinfo=timezone.utc)).total_seconds() > 900:
            db.delete(pending)
            db.commit()
            pending = None
    try:
        if message.get("type") == "audio":
            transcript = transcribe_audio(message.get("audio", {}).get("id", ""))
        elif message.get("type") == "text":
            transcript = message.get("text", {}).get("body", "").strip()
        else:
            send_text(sender, "Please send a voice note or a short text message.")
            return
        if not transcript:
            send_text(sender, "I couldn't hear that clearly. Please send the voice note again.")
            return
        full_text = f"Previous request: {pending.transcript}\nClarification: {transcript}" if pending else transcript
        try:
            reply, language, needs_clarification = handle_business_request(shop.id, message_id, full_text)
        except Exception:
            log.exception("Could not interpret or record message %s", message_id)
            reply, language, needs_clarification = "I couldn't safely process that. Please repeat the request, including item, quantity, and price.", shop.language, False
        localized = localized_reply(reply, language)
        try:
            send_voice(sender, localized)
        except Exception:
            log.info("Voice reply unavailable; sending text", exc_info=True)
            send_text(sender, localized)
    except Exception:
        log.exception("Could not handle inbound message %s", message_id)
        try:
            send_text(sender, "Sorry, I couldn't process that message. Please try again shortly.")
        except Exception:
            log.exception("Could not send error response")

"""PDF e-tickets and hotel vouchers (ReportLab, QR codes via reportlab's built-in QR widget)."""

from datetime import datetime
from io import BytesIO

from reportlab.graphics import renderPDF
from reportlab.graphics.barcode import qr
from reportlab.graphics.shapes import Drawing
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.pdfgen import canvas

from ..models import FlightBooking, HotelBooking
from .serializers import cancellation_policy_text, to_local

BRAND = colors.HexColor("#0f4c81")
MUTED = colors.HexColor("#64748b")


def _qr(c: canvas.Canvas, data: str, x: float, y: float, size: float) -> None:
    widget = qr.QrCodeWidget(data)
    x0, y0, x1, y1 = widget.getBounds()
    d = Drawing(size, size, transform=[size / (x1 - x0), 0, 0, size / (y1 - y0), 0, 0])
    d.add(widget)
    renderPDF.draw(d, c, x, y)


def _header(c: canvas.Canvas, title: str, subtitle: str) -> float:
    w, h = A4
    c.setFillColor(BRAND)
    c.rect(0, h - 32 * mm, w, 32 * mm, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont("Helvetica-Bold", 22)
    c.drawString(20 * mm, h - 16 * mm, "SkyStay Travel")
    c.setFont("Helvetica", 11)
    c.drawString(20 * mm, h - 24 * mm, subtitle)
    c.setFont("Helvetica-Bold", 14)
    c.drawRightString(w - 20 * mm, h - 16 * mm, title)
    c.setFillColor(colors.black)
    return h - 44 * mm


def _kv(c: canvas.Canvas, x: float, y: float, label: str, value: str, big: bool = False) -> None:
    c.setFillColor(MUTED)
    c.setFont("Helvetica", 8)
    c.drawString(x, y, label.upper())
    c.setFillColor(colors.black)
    c.setFont("Helvetica-Bold", 16 if big else 11)
    c.drawString(x, y - (6.5 if big else 5) * mm, value)


def _fmt(dt_iso: str) -> str:
    return datetime.fromisoformat(dt_iso).strftime("%a %d %b %Y, %H:%M")


def flight_eticket_pdf(booking: FlightBooking) -> bytes:
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(f"E-Ticket {booking.pnr}")
    w, _ = A4

    # group rows per passenger -> one page each
    by_pax: dict[tuple, list] = {}
    for p in booking.passengers:
        by_pax.setdefault((p.full_name, p.passport_no), []).append(p)

    for (name, passport), rows in by_pax.items():
        rows.sort(key=lambda r: r.flight.departure_time)
        y = _header(c, "E-TICKET / ITINERARY RECEIPT", f"Booking status: {booking.status}")
        _kv(c, 20 * mm, y, "Booking reference (PNR)", booking.pnr, big=True)
        _kv(c, 80 * mm, y, "Passenger", name.upper())
        _kv(c, 140 * mm, y, "Passport", passport or "-")
        y -= 18 * mm
        _kv(c, 20 * mm, y, "Issued", booking.created_at.strftime("%d %b %Y"))
        _kv(c, 80 * mm, y, "Total paid (all passengers)", f"{booking.currency} {booking.total_amount:,.2f}")
        y -= 16 * mm

        for r in rows:
            f = r.flight
            c.setStrokeColor(colors.HexColor("#cbd5e1"))
            c.roundRect(20 * mm, y - 38 * mm, w - 40 * mm, 40 * mm, 3 * mm, stroke=1, fill=0)
            c.setFillColor(BRAND)
            c.setFont("Helvetica-Bold", 12)
            c.drawString(25 * mm, y - 6 * mm, f"{f.airline.name} · {f.flight_number}")
            c.setFillColor(colors.black)
            c.setFont("Helvetica-Bold", 20)
            c.drawString(25 * mm, y - 18 * mm, f.origin_code)
            c.drawString(80 * mm, y - 18 * mm, "to")
            c.drawString(95 * mm, y - 18 * mm, f.dest_code)
            c.setFont("Helvetica", 9)
            c.drawString(25 * mm, y - 24 * mm, f"{f.origin.city} - {_fmt(to_local(f.departure_time, f.origin.timezone).isoformat())} (local)")
            c.drawString(25 * mm, y - 29 * mm, f"{f.destination.city} - {_fmt(to_local(f.arrival_time, f.destination.timezone).isoformat())} (local)")
            c.drawString(25 * mm, y - 34 * mm, f"Status: {f.status.replace('_', ' ')}" + (f"  |  Gate {f.gate}" if f.gate else ""))
            c.setFont("Helvetica-Bold", 10)
            c.drawRightString(w - 25 * mm, y - 8 * mm, f"Seat {r.seat.seat_number}")
            c.setFont("Helvetica", 9)
            c.drawRightString(w - 25 * mm, y - 14 * mm, r.seat.cabin_class.replace("_", " "))
            c.drawRightString(w - 25 * mm, y - 20 * mm, f"Ticket {r.ticket_number}")
            y -= 46 * mm
            if y < 70 * mm:
                c.showPage()
                y = _header(c, "E-TICKET (continued)", f"PNR {booking.pnr}")

        _qr(c, f"SKYSTAY|PNR:{booking.pnr}|PAX:{name}|TKT:{rows[0].ticket_number}", 20 * mm, 28 * mm, 34 * mm)
        c.setFont("Helvetica", 8)
        c.setFillColor(MUTED)
        c.drawString(60 * mm, 50 * mm, "Present this QR code at check-in and the boarding gate.")
        c.drawString(60 * mm, 45 * mm, "Check-in closes 60 minutes before departure. Carry a valid passport.")
        c.drawString(60 * mm, 40 * mm, "Times shown are local to each airport. Flight status can change - see your SkyStay itinerary.")
        c.setFillColor(colors.black)
        c.showPage()
    c.save()
    return buf.getvalue()


def hotel_voucher_pdf(b: HotelBooking) -> bytes:
    buf = BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    c.setTitle(f"Hotel voucher {b.confirmation_code}")
    w, _ = A4
    y = _header(c, "HOTEL VOUCHER", f"Booking status: {b.status}")
    _kv(c, 20 * mm, y, "Confirmation code", b.confirmation_code, big=True)
    _kv(c, 100 * mm, y, "Guest", b.guest_name.upper())
    y -= 20 * mm
    c.setFont("Helvetica-Bold", 16)
    c.drawString(20 * mm, y, b.hotel.name)
    c.setFont("Helvetica", 10)
    c.drawString(20 * mm, y - 6 * mm, f"{b.hotel.star_rating}-star · {b.hotel.address}, {b.hotel.city}")
    y -= 20 * mm
    nights = (b.check_out - b.check_in).days
    _kv(c, 20 * mm, y, "Check-in (from 14:00)", b.check_in.strftime("%a %d %b %Y"))
    _kv(c, 80 * mm, y, "Check-out (by 11:00)", b.check_out.strftime("%a %d %b %Y"))
    _kv(c, 140 * mm, y, "Nights", str(nights))
    y -= 16 * mm
    _kv(c, 20 * mm, y, "Room", f"{b.rooms_count} × {b.room.room_type}")
    _kv(c, 80 * mm, y, "Guests", str(b.guests))
    _kv(c, 140 * mm, y, "Total paid", f"{b.currency} {b.total_amount:,.2f}")
    y -= 16 * mm
    _kv(c, 20 * mm, y, "Taxes included", f"{b.currency} {b.tax_amount:,.2f}")
    y -= 16 * mm
    c.setFont("Helvetica", 9)
    c.setFillColor(MUTED)
    c.drawString(20 * mm, y, "Cancellation policy: " + cancellation_policy_text(b.hotel.free_cancellation_hours))
    c.setFillColor(colors.black)
    _qr(c, f"SKYSTAY|HOTEL:{b.confirmation_code}|GUEST:{b.guest_name}", 20 * mm, 40 * mm, 34 * mm)
    c.setFont("Helvetica", 8)
    c.drawString(60 * mm, 55 * mm, "Show this voucher and a photo ID at reception.")
    c.showPage()
    c.save()
    return buf.getvalue()

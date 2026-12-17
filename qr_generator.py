"""UPI QR code generator.

Builds the QR image that is sent to the customer on the payment step.
The QR is placed inside the frame image (frame.png) and the amount is written below it.
"""
import io
import os
import re

from PIL import Image, ImageDraw, ImageFont
import qrcode

# ==========================================
# 📸 QR CODE & CUSTOM FRAME GENERATOR
# ==========================================
FRAME_QR_BOX = (485, 552, 1562, 1631)      
QR_PADDING = 26                             
FRAME_RUPEE_RIGHT = 1160                    
FRAME_AMOUNT_BOX = (1061, 1742, 1445, 1872) 
AMOUNT_MAX_FONT = 100
AMOUNT_MIN_FONT = 40

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
FRAME_PATH = os.path.join(BASE_DIR, "frame.png")
FONT_PATHS = [
    os.path.join(BASE_DIR, "Roboto-Bold.ttf"),
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
]

def _load_amount_font(size):
    from PIL import ImageFont
    for path in FONT_PATHS:
        if os.path.exists(path):
            try: return ImageFont.truetype(path, size)
            except Exception: pass
    try:
        import urllib.request
        target = os.path.join(BASE_DIR, "Roboto-Bold.ttf")
        urllib.request.urlretrieve("https://github.com/google/fonts/raw/main/ofl/roboto/Roboto-Bold.ttf", target)
        return ImageFont.truetype(target, size)
    except Exception: pass
    return ImageFont.load_default(size=size)

def generate_upi_qr(amount, order_id, upi_id, merchant_name):
    """Returns (image bytes buffer, clean amount text). upi_id and merchant_name come from the bot settings."""
    clean_amt = re.sub(r"[^\d.]", "", str(amount))
    upi_url = f"upi://pay?pa={upi_id}&pn={merchant_name}&am={clean_amt}&cu=INR&tn=Order_{order_id}"

    qr = qrcode.QRCode(version=None, error_correction=qrcode.constants.ERROR_CORRECT_H, box_size=10, border=1)
    qr.add_data(upi_url)
    qr.make(fit=True)
    qr_img = qr.make_image(fill_color="black", back_color="white").convert("RGBA")

    try:
        background = Image.open(FRAME_PATH).convert("RGBA")
        box_l, box_t, box_r, box_b = FRAME_QR_BOX
        qr_size = min(box_r - box_l + 1, box_b - box_t + 1) - 2 * QR_PADDING
        qr_img = qr_img.resize((qr_size, qr_size), Image.Resampling.LANCZOS)

        mask = Image.new("L", (qr_size, qr_size), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, qr_size, qr_size), int(qr_size * 0.06), fill=255)
        qr_img.putalpha(mask)

        qr_x = (box_l + box_r + 1) // 2 - qr_size // 2
        qr_y = (box_t + box_b + 1) // 2 - qr_size // 2
        background.paste(qr_img, (qr_x, qr_y), qr_img)

        draw = ImageDraw.Draw(background)
        amt_text = clean_amt
        f_l, f_t, f_r, f_b = FRAME_AMOUNT_BOX
        text_left = FRAME_RUPEE_RIGHT + 22
        text_right_limit = f_r - 20
        avail_w = text_right_limit - text_left
        field_cy = (f_t + f_b) // 2

        font = None
        for size in range(AMOUNT_MAX_FONT, AMOUNT_MIN_FONT - 1, -2):
            candidate = _load_amount_font(size)
            l, t, r, b = candidate.getbbox(amt_text)
            if (r - l) <= avail_w:
                font = candidate
                break
        if font is None:
            font = _load_amount_font(AMOUNT_MIN_FONT)

        l, t, r, b = font.getbbox(amt_text)
        ct_l, ct_t, ct_r, ct_b = font.getbbox("0")
        text_x = text_left - l
        text_y = field_cy - (ct_t + ct_b) // 2
        draw.text((text_x, text_y), amt_text, font=font, fill="#1D3B70")

        final_img = background
    except Exception as ec:
        print(f"⚠️ Frame Error: {ec}")
        final_img = qr_img

    bio = io.BytesIO()
    final_img.save(bio, "PNG")
    bio.seek(0)
    return bio, clean_amt



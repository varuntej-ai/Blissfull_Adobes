"""
Blissful Adobes Hotel Booking System - Backend Application
----------------------------------------------------------
Built with Python Flask and AWS Boto3.
Features:
  - Room & Hotel Catalog with Categories, Budget Tiers, and Locations
  - Coupon Codes & Discount Engine (/api/validate-coupon + server-side verification)
  - Real-Time Online Hotel Finder via OpenStreetMap Overpass API (/explore & /api/live-hotels)
  - Amazon DynamoDB (Rooms, Bookings, Inquiries tables)
  - Amazon SNS (Real-time booking, cancellation & inquiry notifications)
  - AWS IAM (EC2 IAM Role or IAM User credentials)
  - Amazon EC2 (Production-ready host/port binding and /health endpoint)
"""

import json
import os
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from decimal import Decimal

import boto3
from botocore.exceptions import ClientError, NoCredentialsError
from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request

# Load environment variables from .env file if present
load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "blissful-adobes-dev-secret-key")

# ==============================================================================
# AWS & APPLICATION CONFIGURATION
# ==============================================================================
AWS_REGION = os.getenv("AWS_REGION", "us-east-1")
ROOMS_TABLE_NAME = os.getenv("DYNAMODB_ROOMS_TABLE", "BlissfulAdobes_Rooms")
BOOKINGS_TABLE_NAME = os.getenv("DYNAMODB_BOOKINGS_TABLE", "BlissfulAdobes_Bookings")
INQUIRIES_TABLE_NAME = os.getenv("DYNAMODB_INQUIRIES_TABLE", "BlissfulAdobes_Inquiries")
SNS_TOPIC_ARN = os.getenv("SNS_TOPIC_ARN", "")

# Set USE_LOCAL_DEMO=true in .env to test locally without an AWS account
USE_LOCAL_DEMO = os.getenv("USE_LOCAL_DEMO", "false").lower() == "true"

# ==============================================================================
# COUPON CODES & DISCOUNTS
# ==============================================================================
COUPONS = {
    "BLISS10": {
        "type": "percent",
        "value": 10,
        "min_spend": 0,
        "description": "10% off any stay",
    },
    "WELCOME20": {
        "type": "percent",
        "value": 20,
        "min_spend": 200,
        "description": "20% off bookings of $200+",
    },
    "WEEKEND15": {
        "type": "percent",
        "value": 15,
        "min_spend": 120,
        "description": "15% off weekend escapes ($120+)",
    },
    "VIP50": {
        "type": "flat",
        "value": 50,
        "min_spend": 250,
        "description": "$50 instant off on bookings $250+",
    },
    "BUDGET25": {
        "type": "flat",
        "value": 25,
        "min_spend": 75,
        "description": "$25 off budget & standard stays ($75+)",
    },
}


def evaluate_coupon(code: str, subtotal: float):
    """Validate a coupon code against subtotal and return discount details."""
    clean_code = (code or "").strip().upper()
    if not clean_code:
        return {"valid": False, "code": "", "discount_amount": 0, "final_price": subtotal, "message": "No coupon applied."}

    coupon = COUPONS.get(clean_code)
    if not coupon:
        return {"valid": False, "code": clean_code, "discount_amount": 0, "final_price": subtotal, "message": f"Invalid coupon code '{clean_code}'."}

    if subtotal < coupon["min_spend"]:
        return {
            "valid": False,
            "code": clean_code,
            "discount_amount": 0,
            "final_price": subtotal,
            "message": f"Code {clean_code} requires a minimum subtotal of ${coupon['min_spend']}.",
        }

    if coupon["type"] == "percent":
        discount = round(subtotal * (coupon["value"] / 100.0), 2)
    else:
        discount = min(float(coupon["value"]), subtotal)

    final_price = max(0.0, round(subtotal - discount, 2))
    return {
        "valid": True,
        "code": clean_code,
        "discount_type": coupon["type"],
        "value": coupon["value"],
        "discount_amount": int(discount) if discount % 1 == 0 else discount,
        "final_price": int(final_price) if final_price % 1 == 0 else final_price,
        "message": f"Applied {clean_code}: {coupon['description']} (-${discount:g})",
    }


# ==============================================================================
# INITIAL SAMPLE ROOMS & PROPERTIES (Multi-Category, Budget Tiers & Locations)
# ==============================================================================
DEFAULT_ROOMS = [
    {
        "room_id": "RM-101",
        "name": "Emerald Canopy Suite",
        "category": "Suite",
        "budget_tier": "Luxury",
        "location": "Palm Valley",
        "price_per_night": 280,
        "max_guests": 3,
        "bed_type": "1 King Bed + Lounge",
        "size_sqft": 680,
        "amenities": ["Private Balcony", "Rain Shower", "High-Speed Wi-Fi", "Espresso Bar", "Breakfast Included"],
        "description": "Surrounded by lush courtyard palms, our signature Emerald Canopy Suite blends warm teak accents with floor-to-ceiling windows.",
        "accent_color": "#1B4332",
        "badge": "Most Popular",
        "is_available": True,
    },
    {
        "room_id": "RM-102",
        "name": "Alabaster Courtyard Deluxe",
        "category": "Deluxe",
        "budget_tier": "Mid-Range",
        "location": "Jaipur Heritage",
        "price_per_night": 195,
        "max_guests": 2,
        "bed_type": "1 Queen Bed",
        "size_sqft": 450,
        "amenities": ["Garden View", "Smart TV", "High-Speed Wi-Fi", "Artisan Mini-Bar", "Workspace"],
        "description": "A serene sanctuary featuring sunlit limestone interiors, plush Egyptian cotton linens, and tranquil courtyard views.",
        "accent_color": "#2D6A4F",
        "badge": "Best Value",
        "is_available": True,
    },
    {
        "room_id": "RM-201",
        "name": "Golden Horizon Villa",
        "category": "Villa",
        "budget_tier": "Luxury",
        "location": "Goa Coast",
        "price_per_night": 450,
        "max_guests": 4,
        "bed_type": "2 King Beds",
        "size_sqft": 1150,
        "amenities": ["Private Plunge Pool", "Butler Service", "Outdoor Dining", "Soaking Tub", "Airport Transfer"],
        "description": "Our crown jewel standalone coastal villa offering unmatched privacy, a heated plunge pool, and dedicated concierge service.",
        "accent_color": "#8C6D1F",
        "badge": "Luxury Villa",
        "is_available": True,
    },
    {
        "room_id": "RM-202",
        "name": "Serenity Garden Twin",
        "category": "Standard",
        "budget_tier": "Budget",
        "location": "Misty Hills",
        "price_per_night": 110,
        "max_guests": 2,
        "bed_type": "2 Twin Beds",
        "size_sqft": 360,
        "amenities": ["Patio Access", "High-Speed Wi-Fi", "Rain Shower", "Tea & Coffee Maker"],
        "description": "Thoughtfully designed for friends or solo travelers seeking calm sophistication, natural textures, and hillside air.",
        "accent_color": "#40916C",
        "badge": "Smart Pick",
        "is_available": True,
    },
    {
        "room_id": "RM-203",
        "name": "Pinecone Budget Express Room",
        "category": "Budget",
        "budget_tier": "Budget",
        "location": "Lake Tahoe",
        "price_per_night": 69,
        "max_guests": 2,
        "bed_type": "1 Double Bed",
        "size_sqft": 260,
        "amenities": ["Free Wi-Fi", "24/7 Check-In", "Work Desk", "Hot Shower"],
        "description": "Clean, cozy, and wallet-friendly lodging near the lakefront trails—ideal for weekend explorers and remote workers.",
        "accent_color": "#3A5A40",
        "badge": "Budget Friendly",
        "is_available": True,
    },
    {
        "room_id": "RM-204",
        "name": "Backpacker Haven Studio",
        "category": "Budget",
        "budget_tier": "Budget",
        "location": "Goa Coast",
        "price_per_night": 55,
        "max_guests": 2,
        "bed_type": "1 Queen Bed",
        "size_sqft": 240,
        "amenities": ["Beach Walk", "High-Speed Wi-Fi", "Air Conditioning", "Locker"],
        "description": "Vibrant, sunlit budget stay just a 5-minute walk from the shoreline cafes and sunset coves.",
        "accent_color": "#588157",
        "badge": "Lowest Rate",
        "is_available": True,
    },
    {
        "room_id": "RM-301",
        "name": "Royal Palm Resort Penthouse",
        "category": "Resort",
        "budget_tier": "Luxury",
        "location": "Udaipur Palace",
        "price_per_night": 360,
        "max_guests": 4,
        "bed_type": "1 King Bed + Sofa Bed",
        "size_sqft": 920,
        "amenities": ["Panoramic Terrace", "Jacuzzi Tub", "Lake View", "High-Speed Wi-Fi", "Breakfast Included"],
        "description": "Elevated above the lakeside gardens with sweeping sunset views, a private jacuzzi terrace, and royal heritage decor.",
        "accent_color": "#1B4332",
        "badge": "Top Floor",
        "is_available": True,
    },
    {
        "room_id": "RM-302",
        "name": "Terracotta Boutique Adobe",
        "category": "Boutique",
        "budget_tier": "Mid-Range",
        "location": "Palm Valley",
        "price_per_night": 165,
        "max_guests": 2,
        "bed_type": "1 King Bed",
        "size_sqft": 510,
        "amenities": ["Fireplace", "Private Veranda", "High-Speed Wi-Fi", "Yoga Mat", "Organic Bath Kit"],
        "description": "Inspired by timeless adobe architecture with warm earthen tones, a cozy hearth, and a shaded veranda.",
        "accent_color": "#9C6644",
        "badge": "Guest Favorite",
        "is_available": True,
    },
]

# In-memory store used only when USE_LOCAL_DEMO=true
LOCAL_STORE = {
    "rooms": [dict(r) for r in DEFAULT_ROOMS],
    "bookings": [],
    "inquiries": [],
}


# ==============================================================================
# AWS BOTO3 CLIENTS & HELPERS
# ==============================================================================
def get_aws_clients():
    """Initialize Boto3 clients for DynamoDB and SNS using IAM Role or credentials."""
    session_kwargs = {"region_name": AWS_REGION}
    aws_key = os.getenv("AWS_ACCESS_KEY_ID")
    aws_secret = os.getenv("AWS_SECRET_ACCESS_KEY")
    if aws_key and aws_secret:
        session_kwargs["aws_access_key_id"] = aws_key
        session_kwargs["aws_secret_access_key"] = aws_secret

    session = boto3.Session(**session_kwargs)
    return session.resource("dynamodb"), session.client("sns")


def convert_decimals(obj):
    """Recursively convert DynamoDB Decimal values into int or float."""
    if isinstance(obj, list):
        return [convert_decimals(item) for item in obj]
    if isinstance(obj, dict):
        return {k: convert_decimals(v) for k, v in obj.items()}
    if isinstance(obj, Decimal):
        return int(obj) if obj % 1 == 0 else float(obj)
    return obj


def send_sns_notification(subject: str, message: str) -> bool:
    """Publish a notification message to Amazon SNS."""
    if USE_LOCAL_DEMO:
        print(f"[LOCAL DEMO SNS] Subject: {subject}\n{message}\n")
        return True

    if not SNS_TOPIC_ARN or "123456789012" in SNS_TOPIC_ARN:
        print("[SNS SKIPPED] Valid SNS_TOPIC_ARN not configured.")
        return False

    try:
        _, sns = get_aws_clients()
        sns.publish(TopicArn=SNS_TOPIC_ARN, Subject=subject[:100], Message=message)
        return True
    except (ClientError, NoCredentialsError) as exc:
        print(f"[SNS ERROR] Could not publish notification: {exc}")
        return False


# ==============================================================================
# DATA ACCESS LAYER (DynamoDB via Boto3 + Local Demo Fallback)
# ==============================================================================
def fetch_all_rooms():
    """Retrieve all rooms from DynamoDB (auto-seeding if table is empty)."""
    if USE_LOCAL_DEMO:
        return LOCAL_STORE["rooms"]

    dynamodb, _ = get_aws_clients()
    table = dynamodb.Table(ROOMS_TABLE_NAME)
    response = table.scan()
    items = response.get("Items", [])

    if not items:
        for room in DEFAULT_ROOMS:
            table.put_item(Item=room)
        items = DEFAULT_ROOMS

    rooms = convert_decimals(items)
    rooms.sort(key=lambda r: r.get("room_id", ""))
    return rooms


def fetch_room_by_id(room_id: str):
    """Retrieve a single room by its partition key room_id."""
    if USE_LOCAL_DEMO:
        return next((r for r in LOCAL_STORE["rooms"] if r["room_id"] == room_id), None)

    dynamodb, _ = get_aws_clients()
    table = dynamodb.Table(ROOMS_TABLE_NAME)
    response = table.get_item(Key={"room_id": room_id})
    item = response.get("Item")
    return convert_decimals(item) if item else None


def save_booking(booking_data: dict):
    """Save a new booking record to DynamoDB."""
    if USE_LOCAL_DEMO:
        LOCAL_STORE["bookings"].append(booking_data)
        return

    dynamodb, _ = get_aws_clients()
    table = dynamodb.Table(BOOKINGS_TABLE_NAME)
    table.put_item(Item=booking_data)


def fetch_bookings(booking_id: str = "", guest_email: str = ""):
    """Fetch bookings filtered by booking_id, guest_email, or return all."""
    if USE_LOCAL_DEMO:
        results = LOCAL_STORE["bookings"]
        if booking_id:
            results = [b for b in results if b["booking_id"].upper() == booking_id.upper()]
        if guest_email:
            results = [b for b in results if b["guest_email"].lower() == guest_email.lower()]
        return sorted(results, key=lambda b: b["created_at"], reverse=True)

    dynamodb, _ = get_aws_clients()
    table = dynamodb.Table(BOOKINGS_TABLE_NAME)

    if booking_id:
        resp = table.get_item(Key={"booking_id": booking_id.upper()})
        item = resp.get("Item")
        return [convert_decimals(item)] if item else []

    resp = table.scan()
    items = convert_decimals(resp.get("Items", []))
    if guest_email:
        items = [b for b in items if b.get("guest_email", "").lower() == guest_email.lower()]
    items.sort(key=lambda b: b.get("created_at", ""), reverse=True)
    return items


def update_booking_status(booking_id: str, new_status: str):
    """Update booking status in DynamoDB."""
    if USE_LOCAL_DEMO:
        for b in LOCAL_STORE["bookings"]:
            if b["booking_id"] == booking_id:
                b["status"] = new_status
                return b
        return None

    dynamodb, _ = get_aws_clients()
    table = dynamodb.Table(BOOKINGS_TABLE_NAME)
    resp = table.update_item(
        Key={"booking_id": booking_id},
        UpdateExpression="SET #st = :s",
        ExpressionAttributeNames={"#st": "status"},
        ExpressionAttributeValues={":s": new_status},
        ReturnValues="ALL_NEW",
    )
    return convert_decimals(resp.get("Attributes"))


def save_inquiry(inquiry_data: dict):
    """Save a guest contact inquiry to DynamoDB."""
    if USE_LOCAL_DEMO:
        LOCAL_STORE["inquiries"].append(inquiry_data)
        return

    dynamodb, _ = get_aws_clients()
    table = dynamodb.Table(INQUIRIES_TABLE_NAME)
    table.put_item(Item=inquiry_data)


def fetch_all_inquiries():
    """Retrieve all guest inquiries from DynamoDB."""
    if USE_LOCAL_DEMO:
        return sorted(LOCAL_STORE["inquiries"], key=lambda i: i["created_at"], reverse=True)

    dynamodb, _ = get_aws_clients()
    table = dynamodb.Table(INQUIRIES_TABLE_NAME)
    resp = table.scan()
    items = convert_decimals(resp.get("Items", []))
    items.sort(key=lambda i: i.get("created_at", ""), reverse=True)
    return items


# ==============================================================================
# REAL-TIME ONLINE HOTEL SEARCH (OpenStreetMap Nominatim + Overpass API)
# ==============================================================================
def fetch_live_hotels_online(city: str, limit: int = 12):
    """
    Fetch real-time hotels in any city using OpenStreetMap Nominatim + Overpass API.
    No API key required. Returns structured hotel cards ready to browse or book.
    """
    clean_city = (city or "").strip()
    if not clean_city:
        return [], "Please enter a city or destination name."

    headers = {"User-Agent": "BlissfulAdobesHotelApp/1.0 (student-project)"}

    # Step 1: Geocode the city via Nominatim
    nom_url = f"https://nominatim.openstreetmap.org/search?q={urllib.parse.quote(clean_city)}&format=json&limit=1"
    req = urllib.request.Request(nom_url, headers=headers)
    with urllib.request.urlopen(req, timeout=10) as resp:
        places = json.loads(resp.read().decode("utf-8"))

    if not places:
        return [], f"Could not locate '{clean_city}'. Try another city name (e.g., Goa, Jaipur, Austin, Paris)."

    lat = float(places[0]["lat"])
    lon = float(places[0]["lon"])
    display_place = places[0].get("display_name", clean_city).split(",")[0]

    # Step 2: Query nearby hotels/resorts/guest houses via Overpass API (10km radius)
    overpass_query = f"""
    [out:json][timeout:12];
    (
      node["tourism"~"hotel|resort|guest_house|hostel|motel"](around:10000,{lat},{lon});
      way["tourism"~"hotel|resort|guest_house|hostel|motel"](around:10000,{lat},{lon});
    );
    out center {limit * 2};
    """
    overpass_url = "https://overpass-api.de/api/interpreter"
    data = urllib.parse.urlencode({"data": overpass_query}).encode("utf-8")
    op_req = urllib.request.Request(overpass_url, data=data, headers=headers)

    with urllib.request.urlopen(op_req, timeout=15) as resp:
        op_data = json.loads(resp.read().decode("utf-8"))

    hotels = []
    seen_names = set()
    for el in op_data.get("elements", []):
        tags = el.get("tags", {})
        name = tags.get("name")
        if not name or name in seen_names:
            continue
        seen_names.add(name)

        tourism_type = tags.get("tourism", "hotel").replace("_", " ").title()
        stars = tags.get("stars", "")
        # Derive a realistic estimated nightly rate & budget tier from OSM tags
        if tourism_type in ("Hostel", "Motel"):
            est_price, tier, cat = 55, "Budget", "Budget"
        elif tourism_type == "Guest House":
            est_price, tier, cat = 85, "Budget", "Budget"
        elif tourism_type == "Resort" or (stars and stars.isdigit() and int(stars) >= 4):
            est_price, tier, cat = 260, "Luxury", "Resort"
        else:
            est_price, tier, cat = 145, "Mid-Range", "Deluxe"

        addr_parts = [tags.get("addr:street", ""), tags.get("addr:city", display_place)]
        address = ", ".join(p for p in addr_parts if p) or display_place

        hotels.append({
            "live_id": f"LIVE-{el.get('id')}",
            "name": name,
            "category": cat,
            "tourism_type": tourism_type,
            "budget_tier": tier,
            "location": display_place,
            "address": address,
            "stars": stars or "Boutique",
            "phone": tags.get("phone") or tags.get("contact:phone") or "Concierge Desk",
            "website": tags.get("website") or tags.get("contact:website") or "",
            "price_per_night": est_price,
        })
        if len(hotels) >= limit:
            break

    return hotels, None


# ==============================================================================
# WEB PAGE ROUTES
# ==============================================================================
@app.route("/")
def home():
    """Home page showcasing featured stays, locations, and active promo codes."""
    try:
        rooms = fetch_all_rooms()
        aws_error = None
    except (ClientError, NoCredentialsError) as exc:
        rooms = []
        aws_error = str(exc)

    locations = sorted({r.get("location", "Palm Valley") for r in rooms})
    return render_template(
        "index.html",
        rooms=rooms[:3],
        all_rooms=rooms,
        locations=locations,
        coupons=COUPONS,
        aws_error=aws_error,
        demo_mode=USE_LOCAL_DEMO,
    )


@app.route("/rooms")
def rooms_page():
    """Rooms catalog page with Category, Budget Tier, Location, Guests & Price filters."""
    category = request.args.get("category", "All")
    budget_tier = request.args.get("budget_tier", "All")
    location = request.args.get("location", "All")
    guests = request.args.get("guests", type=int, default=1)
    max_price = request.args.get("max_price", type=int, default=1000)

    try:
        all_rooms = fetch_all_rooms()
        locations = sorted({r.get("location", "Palm Valley") for r in all_rooms})
        categories = sorted({r.get("category", "Standard") for r in all_rooms})
        filtered = [
            r for r in all_rooms
            if (category == "All" or r.get("category") == category)
            and (budget_tier == "All" or r.get("budget_tier") == budget_tier)
            and (location == "All" or r.get("location") == location)
            and r.get("max_guests", 1) >= guests
            and r.get("price_per_night", 0) <= max_price
        ]
        aws_error = None
    except (ClientError, NoCredentialsError) as exc:
        filtered, locations, categories = [], [], []
        aws_error = str(exc)

    return render_template(
        "rooms.html",
        rooms=filtered,
        locations=locations,
        categories=categories,
        selected_category=category,
        selected_budget=budget_tier,
        selected_location=location,
        selected_guests=guests,
        selected_max_price=max_price,
        aws_error=aws_error,
        demo_mode=USE_LOCAL_DEMO,
    )


@app.route("/explore")
def explore_page():
    """Real-time online hotel finder powered by OpenStreetMap Overpass API."""
    city = request.args.get("city", "").strip()
    hotels = []
    error = None
    if city:
        try:
            hotels, error = fetch_live_hotels_online(city)
        except Exception as exc:
            error = f"Unable to reach live hotel service: {exc}"
    return render_template("explore.html", city=city, hotels=hotels, error=error, demo_mode=USE_LOCAL_DEMO)


@app.route("/book", methods=["GET", "POST"])
def book_page():
    """Reservation form with coupon code support (catalog rooms + live online hotels)."""
    rooms = []
    aws_error = None
    try:
        rooms = fetch_all_rooms()
    except (ClientError, NoCredentialsError) as exc:
        aws_error = str(exc)

    # Support booking either a catalog room_id or a live online hotel via query/form params
    live_hotel_name = request.values.get("live_hotel_name", "").strip()
    live_hotel_location = request.values.get("live_hotel_location", "").strip()
    live_hotel_price = request.values.get("live_hotel_price", type=float, default=0)

    selected_room_id = request.values.get("room_id") or (rooms[0]["room_id"] if rooms else "")
    check_in_param = request.args.get("check_in", "")
    check_out_param = request.args.get("check_out", "")
    guests_param = request.args.get("guests", "2")

    if request.method == "POST":
        room_id = request.form.get("room_id", "").strip()
        guest_name = request.form.get("guest_name", "").strip()
        guest_email = request.form.get("guest_email", "").strip()
        guest_phone = request.form.get("guest_phone", "").strip()
        check_in_str = request.form.get("check_in", "").strip()
        check_out_str = request.form.get("check_out", "").strip()
        guests_count = int(request.form.get("guests_count", 1))
        coupon_code = request.form.get("coupon_code", "").strip().upper()
        special_requests = request.form.get("special_requests", "").strip()

        if live_hotel_name and live_hotel_price > 0:
            room = {
                "room_id": room_id or f"LIVE-{uuid.uuid4().hex[:6].upper()}",
                "name": f"{live_hotel_name} ({live_hotel_location})",
                "price_per_night": live_hotel_price,
            }
        else:
            room = fetch_room_by_id(room_id) if not aws_error else None

        if not room:
            return render_template(
                "book.html",
                rooms=rooms,
                selected_room_id=room_id,
                coupons=COUPONS,
                error="Selected room was not found.",
                aws_error=aws_error,
                demo_mode=USE_LOCAL_DEMO,
            )

        try:
            d_in = datetime.strptime(check_in_str, "%Y-%m-%d")
            d_out = datetime.strptime(check_out_str, "%Y-%m-%d")
            nights = (d_out - d_in).days
            if nights <= 0:
                raise ValueError("Check-out date must be after check-in date.")
        except ValueError as err:
            return render_template(
                "book.html",
                rooms=rooms,
                selected_room_id=room_id,
                coupons=COUPONS,
                error=str(err),
                aws_error=aws_error,
                demo_mode=USE_LOCAL_DEMO,
            )

        subtotal_price = round(float(room["price_per_night"]) * nights, 2)
        coupon_res = evaluate_coupon(coupon_code, subtotal_price)
        discount_amount = coupon_res["discount_amount"] if coupon_res["valid"] else 0
        final_price = coupon_res["final_price"] if coupon_res["valid"] else subtotal_price

        booking_id = f"BA-{uuid.uuid4().hex[:8].upper()}"
        booking_record = {
            "booking_id": booking_id,
            "room_id": room["room_id"],
            "room_name": room["name"],
            "guest_name": guest_name,
            "guest_email": guest_email,
            "guest_phone": guest_phone,
            "check_in": check_in_str,
            "check_out": check_out_str,
            "nights": nights,
            "guests_count": guests_count,
            "subtotal_price": int(subtotal_price) if subtotal_price % 1 == 0 else Decimal(str(subtotal_price)),
            "coupon_code": coupon_res["code"] if coupon_res["valid"] else "None",
            "discount_amount": int(discount_amount) if float(discount_amount) % 1 == 0 else Decimal(str(discount_amount)),
            "total_price": int(final_price) if float(final_price) % 1 == 0 else Decimal(str(final_price)),
            "special_requests": special_requests or "None",
            "status": "Confirmed",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

        try:
            save_booking(booking_record)
            display_record = convert_decimals(booking_record)
            sns_msg = (
                f"New Hotel Reservation Confirmed!\n\n"
                f"Booking ID: {booking_id}\n"
                f"Guest: {guest_name} ({guest_email}, {guest_phone})\n"
                f"Room/Hotel: {room['name']} ({room['room_id']})\n"
                f"Dates: {check_in_str} to {check_out_str} ({nights} night(s))\n"
                f"Guests: {guests_count}\n"
                f"Subtotal: ${display_record['subtotal_price']}\n"
                f"Coupon: {display_record['coupon_code']} (-${display_record['discount_amount']})\n"
                f"Final Total: ${display_record['total_price']}\n"
                f"Special Requests: {display_record['special_requests']}"
            )
            send_sns_notification(f"Blissful Adobes - Booking Confirmed ({booking_id})", sns_msg)
            return render_template(
                "book.html",
                rooms=rooms,
                selected_room_id=room_id,
                coupons=COUPONS,
                confirmed_booking=display_record,
                aws_error=None,
                demo_mode=USE_LOCAL_DEMO,
            )
        except (ClientError, NoCredentialsError) as exc:
            return render_template(
                "book.html",
                rooms=rooms,
                selected_room_id=room_id,
                coupons=COUPONS,
                error=f"AWS DynamoDB Error: {exc}",
                aws_error=str(exc),
                demo_mode=USE_LOCAL_DEMO,
            )

    return render_template(
        "book.html",
        rooms=rooms,
        selected_room_id=selected_room_id,
        live_hotel_name=live_hotel_name,
        live_hotel_location=live_hotel_location,
        live_hotel_price=live_hotel_price,
        check_in=check_in_param,
        check_out=check_out_param,
        guests_count=guests_param,
        coupons=COUPONS,
        aws_error=aws_error,
        demo_mode=USE_LOCAL_DEMO,
    )


@app.route("/my-bookings", methods=["GET", "POST"])
def my_bookings_page():
    """Allow guests to search reservations by Booking ID or Email and cancel if needed."""
    booking_id = request.values.get("booking_id", "").strip()
    guest_email = request.values.get("guest_email", "").strip()
    bookings = []
    message = None
    aws_error = None

    if request.method == "POST" and request.form.get("action") == "cancel":
        cancel_id = request.form.get("cancel_booking_id", "").strip()
        try:
            updated = update_booking_status(cancel_id, "Cancelled")
            if updated:
                send_sns_notification(
                    f"Blissful Adobes - Booking Cancelled ({cancel_id})",
                    f"Reservation {cancel_id} for {updated.get('guest_name')} ({updated.get('room_name')}) has been cancelled.",
                )
                message = f"Reservation {cancel_id} has been cancelled."
            bookings = fetch_bookings(booking_id=cancel_id)
        except (ClientError, NoCredentialsError) as exc:
            aws_error = str(exc)
    elif booking_id or guest_email:
        try:
            bookings = fetch_bookings(booking_id=booking_id, guest_email=guest_email)
        except (ClientError, NoCredentialsError) as exc:
            aws_error = str(exc)

    return render_template(
        "my_bookings.html",
        bookings=bookings,
        booking_id=booking_id,
        guest_email=guest_email,
        message=message,
        aws_error=aws_error,
        demo_mode=USE_LOCAL_DEMO,
    )


@app.route("/contact", methods=["GET", "POST"])
def contact_page():
    """Contact & concierge inquiry page backed by DynamoDB and Amazon SNS."""
    submitted = False
    aws_error = None

    if request.method == "POST":
        inquiry_id = f"INQ-{uuid.uuid4().hex[:8].upper()}"
        inquiry = {
            "inquiry_id": inquiry_id,
            "name": request.form.get("name", "").strip(),
            "email": request.form.get("email", "").strip(),
            "phone": request.form.get("phone", "").strip(),
            "subject": request.form.get("subject", "").strip(),
            "message": request.form.get("message", "").strip(),
            "status": "Open",
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        try:
            save_inquiry(inquiry)
            send_sns_notification(
                f"Blissful Adobes - New Inquiry ({inquiry_id})",
                f"From: {inquiry['name']} ({inquiry['email']}, {inquiry['phone']})\n"
                f"Subject: {inquiry['subject']}\n\nMessage:\n{inquiry['message']}",
            )
            submitted = True
        except (ClientError, NoCredentialsError) as exc:
            aws_error = str(exc)

    return render_template("contact.html", submitted=submitted, aws_error=aws_error, demo_mode=USE_LOCAL_DEMO)


@app.route("/admin", methods=["GET", "POST"])
def admin_page():
    """Staff dashboard to manage bookings, view inquiries, and monitor AWS status."""
    aws_error = None
    message = None

    if request.method == "POST":
        action = request.form.get("action")
        target_id = request.form.get("booking_id", "")
        new_status = request.form.get("status", "")
        if action == "update_status" and target_id and new_status:
            try:
                update_booking_status(target_id, new_status)
                message = f"Updated booking {target_id} to {new_status}."
            except (ClientError, NoCredentialsError) as exc:
                aws_error = str(exc)

    try:
        rooms = fetch_all_rooms()
        bookings = fetch_bookings()
        inquiries = fetch_all_inquiries()
    except (ClientError, NoCredentialsError) as exc:
        rooms, bookings, inquiries = [], [], []
        aws_error = str(exc)

    total_revenue = sum(float(b.get("total_price", 0)) for b in bookings if b.get("status") != "Cancelled")

    return render_template(
        "admin.html",
        rooms=rooms,
        bookings=bookings,
        inquiries=inquiries,
        total_revenue=round(total_revenue, 2),
        message=message,
        aws_error=aws_error,
        demo_mode=USE_LOCAL_DEMO,
    )


# ==============================================================================
# REST API & EC2 HEALTH CHECK ENDPOINTS
# ==============================================================================
@app.route("/health")
def health_check():
    """Health check endpoint for Amazon EC2 / Application Load Balancer."""
    return jsonify(
        {
            "status": "healthy",
            "service": "Blissful Adobes Hotel Booking System",
            "mode": "local_demo" if USE_LOCAL_DEMO else "aws_boto3",
            "region": AWS_REGION,
        }
    ), 200


@app.route("/api/rooms")
def api_rooms():
    """JSON API returning all rooms."""
    try:
        return jsonify({"rooms": fetch_all_rooms()}), 200
    except (ClientError, NoCredentialsError) as exc:
        return jsonify({"error": str(exc)}), 500


@app.route("/api/validate-coupon", methods=["GET", "POST"])
def api_validate_coupon():
    """JSON API to validate coupon codes and compute discounted totals."""
    data = request.get_json(silent=True) or {}
    code = request.args.get("code") or data.get("code", "")
    subtotal = request.args.get("subtotal", type=float)
    if subtotal is None:
        subtotal = float(data.get("subtotal", 0))
    return jsonify(evaluate_coupon(code, subtotal)), 200


@app.route("/api/live-hotels")
def api_live_hotels():
    """JSON API to fetch real-time hotels online for a given city."""
    city = request.args.get("city", "").strip()
    try:
        hotels, err = fetch_live_hotels_online(city)
        if err:
            return jsonify({"hotels": [], "error": err}), 400
        return jsonify({"city": city, "count": len(hotels), "hotels": hotels}), 200
    except Exception as exc:
        return jsonify({"hotels": [], "error": str(exc)}), 502


if __name__ == "__main__":
    port = int(os.getenv("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=os.getenv("FLASK_DEBUG", "false").lower() == "true")

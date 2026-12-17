# Blissful Adobes Hotel Booking System

A modern, responsive, cloud-ready hotel reservation web application built with **Python Flask**, **HTML/CSS/JavaScript**, and **AWS Services** (**Amazon DynamoDB**, **Amazon SNS**, **AWS IAM**, and **Amazon EC2**) via **Boto3**.

---

## 1. Key Features

- **Multi-Category, Budget Tier & Location Catalog (`/rooms`)**:
  - **Categories**: `Budget`, `Standard`, `Deluxe`, `Boutique`, `Suite`, `Villa`, `Resort`
  - **Budget Tiers**: `Budget` ($55–$110), `Mid-Range` ($150–$220), `Luxury` ($280+)
  - **Locations**: `Palm Valley`, `Goa Coast`, `Misty Hills`, `Jaipur Heritage`, `Lake Tahoe`, `Udaipur Palace`
- **Coupon Codes & Discount Engine (`/book` & `/api/validate-coupon`)**:
  - `BLISS10` — 10% off any stay
  - `WELCOME20` — 20% off bookings of $200+
  - `WEEKEND15` — 15% off bookings of $120+
  - `VIP50` — $50 flat off on bookings of $250+
  - `BUDGET25` — $25 flat off on stays of $75+
  - Real-time client-side preview + strict server-side verification stored in DynamoDB.
- **Real-Time Online Hotel Finder (`/explore` & `/api/live-hotels`)**:
  - Fetches live hotels, resorts, hostels, and guest houses for any city worldwide using **OpenStreetMap Nominatim + Overpass API** (no API key required) and lets guests book them directly.
- **AWS Boto3 Integration**:
  - **Amazon DynamoDB**: `BlissfulAdobes_Rooms`, `BlissfulAdobes_Bookings`, `BlissfulAdobes_Inquiries`
  - **Amazon SNS**: Instant notifications on bookings, cancellations, and inquiries
  - **AWS IAM**: Supports EC2 IAM Roles or IAM User credentials
  - **Amazon EC2**: Production-ready host/port binding (`0.0.0.0:5000`), Gunicorn support, and `/health` endpoint

---

## 2. Folder Structure

```text
blissful-adobes-hotel/
├── app.py                  # Flask backend, Boto3 AWS integration, coupons & live hotel API
├── requirements.txt        # Python dependencies (Flask, Boto3, python-dotenv, Gunicorn)
├── .env.example            # Environment variable template
├── README.md               # Complete project documentation & AWS setup guide
└── templates/              # All HTML files (with embedded CSS & JavaScript, no static/ folder)
    ├── index.html          # Home page, promo codes, destination chips, quick search
    ├── rooms.html          # Filter by Location, Budget Tier, Category, Guests & Max Price
    ├── explore.html        # Real-time online hotel finder (OpenStreetMap Overpass API)
    ├── book.html           # Reservation form with live coupon code validator
    ├── my_bookings.html    # Booking lookup & cancellation
    ├── contact.html        # Concierge inquiry form
    └── admin.html          # Staff operations dashboard
```

---

## 3. DynamoDB Database Design & Manual AWS Console Setup

| Table Name | Partition Key (Type) | Purpose |
| :--- | :--- | :--- |
| `BlissfulAdobes_Rooms` | `room_id` (String) | Room catalog with `location`, `budget_tier`, `category`, `price_per_night`, `amenities` (auto-seeded if empty) |
| `BlissfulAdobes_Bookings` | `booking_id` (String) | Guest bookings including `subtotal_price`, `coupon_code`, `discount_amount`, `total_price`, and `status` |
| `BlissfulAdobes_Inquiries` | `inquiry_id` (String) | Concierge/contact form messages |

### Create Tables Manually in AWS Console
1. Open **Amazon DynamoDB** in AWS Console (e.g., `us-east-1`) and click **Create table**.
2. Create `BlissfulAdobes_Rooms` with Partition key `room_id` (**String**).
3. Create `BlissfulAdobes_Bookings` with Partition key `booking_id` (**String**).
4. Create `BlissfulAdobes_Inquiries` with Partition key `inquiry_id` (**String**).

---

## 4. Amazon SNS & AWS IAM Setup

1. **Amazon SNS**: Create a Standard topic named `BlissfulAdobes-Notifications`, add an **Email** subscription, confirm it, and set `SNS_TOPIC_ARN` in `.env`.
2. **AWS IAM**: Create a policy allowing `dynamodb:GetItem`, `PutItem`, `UpdateItem`, `Scan`, `Query` on the three tables above and `sns:Publish` on your SNS topic. Attach it to an **EC2 IAM Role** (`BlissfulAdobesEC2Role`) for EC2 deployment, or an IAM User for local runs.

---

## 5. Running Locally & Deploying on Amazon EC2

### Local Run
```bash
pip install -r requirements.txt
cp .env.example .env
# Set USE_LOCAL_DEMO=true to test without AWS, or false with AWS credentials
python app.py
```

### Amazon EC2 Deployment
1. Launch an Ubuntu/Amazon Linux EC2 instance with port `5000` (or `80`) open in its Security Group and attach `BlissfulAdobesEC2Role`.
2. Install dependencies, configure `.env` (`USE_LOCAL_DEMO=false`), and start with Gunicorn:
   ```bash
   gunicorn --bind 0.0.0.0:5000 --workers 2 app:app
   ```
3. Verify `http://<EC2-PUBLIC-IP>:5000/health`.

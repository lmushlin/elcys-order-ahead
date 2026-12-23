# Elcy's Cafe: Online Order-Ahead System

A full-stack web app that lets customers of Elcy's Cafe, a coffee shop next to the Glenside, Pennsylvania train station, order and pay ahead online and pick up at the counter. Built for a real client by a 5-person team in BMGT407: Information Systems Projects at the University of Maryland (Fall 2026).

**Stack:** Python · Flask · Jinja · SQLAlchemy · SQLite · Bootstrap 5 · Square APIs · Google Gemini API

![Order Ahead menu](images/order-ahead-menu.png)

## The problem

Elcy's sits next to a train station that averages about 700 weekday boardings, but commuters skip the morning line because they can't risk missing their train. The owners wanted to win them back with mobile ordering without losing the cafe's community feel. The goal: raise weekly orders 5% over the cafe's baseline of about 850 a week.

## What it does

**Customers** (no account needed)
- Browse the online menu by category and customize drinks and food (size, milk, shots, flavors, sweeteners and more)
- Edit or remove items in the cart, then pay by card or Google Pay through Square
- Track the order live (Received, In Prep, Ready) on a private link

**Kitchen staff**
- Work orders from a live Kitchen Queue and print tickets
- Pause an item, an add-on or all online ordering for 15, 30 or 60 minutes or the rest of the day
- Turn on Busy mode to add 15 minutes to pickup estimates during a rush

**Owner (admin)**
- Choose which items and add-on options are sold online, one at a time or a whole group at once
- Sync the menu, prices and photos from Square
- See sales analytics and ask an AI assistant questions about the data
- Manage staff accounts

## Screenshots

| Customize an item | Checkout with Square |
|---|---|
| ![Customize page](images/customize.png) | ![Checkout](images/checkout-square.png) |

| Order tracking | Kitchen Queue |
|---|---|
| ![Order tracking](images/order-tracking.png) | ![Kitchen Queue](images/kitchen-queue.png) |

**Menu Management, Item Options tab**

![Menu Management](images/menu-management-item-options.png)

## My contributions (Lily Mushlin)

- **Customer ordering flow:** the Order Ahead menu, the customize page and the session-based cart with edit and remove, with server-side validation of every option, quantity and price
- **Menu Management:** Items and Item Options tabs, search, category filters and A–Z / Z–A sorting, and switches that turn single options or whole option groups (like all milks) on or off
- **Pause Controls:** Items and Item Options tabs that match Menu Management
- **Front end:** the homepage, Full Menu and responsive phone layout
- **Documentation:** the client user manual

## How it works

- **Flask routes** handle each page. Pages that only read data use GET, and anything that changes data uses POST, then redirects back (Post/Redirect/Get).
- **SQLAlchemy** models in `models.py` define 12 tables, stored in SQLite.
- **The cart lives in Flask's signed session** until payment, so nothing is saved for orders that are never paid.
- **Prices are never taken from the browser.** The server recalculates the total with 6% tax and checks it against Square's total before charging.
- **Card details never reach our server.** Square's Web Payments SDK turns the card into a one-time token in the browser.
- **Staff pages are protected** by Flask-Login with hashed passwords and a role check on every route.

## Running it locally

1. Install the packages:
   ```bash
   pip install -r requirements.txt
   ```
2. Set your own keys as environment variables. The app works without them, but checkout and the AI assistant need them.
   ```bash
   export SECRET_KEY="any-long-random-string"
   export SQUARE_APPLICATION_ID="your-square-sandbox-application-id"
   export SQUARE_ACCESS_TOKEN="your-square-sandbox-access-token"
   export SQUARE_LOCATION_ID="your-square-sandbox-location-id"
   export GEMINI_API_KEY="your-gemini-api-key"
   ```
3. Create the database with sample menu data, then start the app:
   ```bash
   python create_db.py
   python app.py
   ```
4. Open http://127.0.0.1:5000

## Team

Ella Brown · Piaoyi Gan · Lily Mushlin · Declan McCarthy · Kavin Seralathan

Client: Amy Chapman and Dan Blank, owners of Elcy's Cafe. Course: BMGT407, Prof. John Bono, University of Maryland.

The app ran live during the Fall 2026 semester and was handed off to the client. This repository is a copy with all API keys and passwords removed.

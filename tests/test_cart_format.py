from src.order.services.cart import CartItem, format_cart, parse_checkout_text


def test_format_cart_empty():
    assert format_cart([]) == "Cart is empty."


def test_format_cart_with_items_total_and_address():
    out = format_cart(
        [CartItem(name="Fan Repair", variant="Ceiling", price="₹199", quantity=1),
         CartItem(name="AC Repair", price="₹499", quantity=2)],
        total="₹1197", address="Amanora Active Arena",
    )
    assert "Fan Repair" in out and "x2" not in out
    assert "AC Repair" in out and "Qty: 2" in out
    assert "₹1197" in out and "Amanora Active Arena" in out


CHECKOUT_TEXT = """UC
Checkout
Send booking details to
+91 9067933535
Address
Home
- D2 wing flat 149, Anant Nagar, Pune, Maharashtra 411043, India
Edit
Slot
Select time & date
Payment Method
Cancellation policy
Electrician
Fan repair
Wall fan repair
Add
2
1
0
₹135
₹149
Decorative fan repair
Add
2
1
0
₹268
₹299
Avoid calling before reaching the location
Coupons and offers
12 offers
Total bill
₹732
₹664
Incl. govt. taxes & charges
You saved ₹68
Add a tip to thank the Professional
₹
50
₹
75
POPULAR
₹
100
Custom
100% of the tip goes to the professional.
Amount to pay
₹664
View breakup
"""


def test_parse_checkout_text_items_bill_and_address():
    data = parse_checkout_text(CHECKOUT_TEXT)
    assert [(i["name"], i["prices"]) for i in data["items"]] == [
        ("Wall fan repair", ["₹135", "₹149"]),
        ("Decorative fan repair", ["₹268", "₹299"]),
    ]
    assert data["total"] == "₹732"
    assert data["amount_to_pay"] == "₹664"
    assert data["address"].startswith("Home – D2 wing flat 149")


def test_parse_checkout_text_empty_page():
    data = parse_checkout_text("")
    assert data == {
        "items": [],
        "total": "",
        "amount_to_pay": "",
        "address": "",
    }


def test_cart_signature_changes_on_quantity_decrement():
    from src.order.services.cart import cart_signature

    before = {"amount_to_pay": "₹664", "total": "₹732",
              "items": [{"name": "Regular fan repair", "prices": ["₹206", "₹229"]}]}
    after = {"amount_to_pay": "₹435", "total": "₹480",
             "items": [{"name": "Regular fan repair", "prices": ["₹206", "₹229"]}]}
    # Same item count, different bill: a quantity decrement is progress.
    assert cart_signature(before) != cart_signature(after)
    assert cart_signature(before) == cart_signature(dict(before))

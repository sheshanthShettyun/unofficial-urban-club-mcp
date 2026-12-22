from src.order.services.cart import CartItem, format_cart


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

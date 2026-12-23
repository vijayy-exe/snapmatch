from app.publiccheck import relay_addresses


def test_reads_main_and_spare_in_order():
    page = 'x var addresses = ["https://main-a.trycloudflare.com","https://spare-b.trycloudflare.com"]; y'
    assert relay_addresses(page) == ["https://main-a.trycloudflare.com", "https://spare-b.trycloudflare.com"]


def test_reads_the_older_single_address_page():
    assert relay_addresses('var target = "https://old-one.trycloudflare.com";') == ["https://old-one.trycloudflare.com"]


def test_ignores_anything_that_is_not_a_quick_tunnel_address():
    assert relay_addresses('var addresses = ["https://evil.example.com"];') == []
    assert relay_addresses("<h1>Back in a moment</h1>") == []

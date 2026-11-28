def test_home_assistant_page_shows_yaml_without_the_token(live_server, hub):
    from playwright.sync_api import sync_playwright

    from wakehub.inventory import ui_setup

    ui_setup(hub, hub.token, "correct horse", client="browser")
    headers = {"Authorization": f"Bearer {hub.token}"}
    import httpx

    httpx.post(
        f"{live_server}/api/v1/devices",
        headers=headers,
        json={"name": "Office PC", "mac": "02:00:00:00:00:61", "host": "10.9.8.31"},
    )
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(live_server + "/")
        page.fill("#ui-password", "correct horse")
        page.click("button[data-cap=ui_login]")
        page.click("aside button[data-page=homeassistant]")
        page.wait_for_function("() => document.querySelector('#ha-yaml') && document.querySelector('#ha-yaml').value.includes('rest_command')")
        text = page.locator("#ha-yaml").input_value()
        assert "!secret wakehub_token" in text
        assert hub.token not in text
        assert "Office PC" in text
        page.uncheck("input[name=ha-kind][value=device]")
        page.click("button[data-cap=homeassistant_yaml]")
        page.wait_for_function("() => !document.querySelector('#ha-yaml').value.includes('/api/v1/devices/')")
        page.set_viewport_size({"width": 800, "height": 900})
        box = page.locator("#ha-yaml")
        assert box.is_visible()
        browser.close()

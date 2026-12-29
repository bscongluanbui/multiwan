from getpass import getpass
from playwright.sync_api import sync_playwright, expect

with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge", headless=True)
    page = browser.new_page()
    page.set_default_timeout(5000)
    page.goto("http://127.0.0.1:8085/")
    expect(page.locator("#welcome")).to_have_text("Đăng nhập")
    page.fill("#name",input("Admin: "))
    page.fill("#password",getpass())
    page.click("#enter")
    expect(page.locator("#online")).to_have_text("2 / 2")
    row = page.locator("#rows tr").first
    row.get_by_text("Tắt", exact=True).click()
    expect(page.locator("#online")).to_have_text("1 / 2")
    row.get_by_text("Bật", exact=True).click()
    expect(page.locator("#online")).to_have_text("2 / 2")
    row.get_by_text("Kết nối lại", exact=True).click()
    expect(page.locator("#jobs div").first).to_contain_text("Thành công")
    expect(row).to_contain_text("31001")
    page.set_viewport_size({"width":390,"height":844})
    assert page.evaluate("document.body.scrollWidth <= innerWidth")
    print("UI PASS", page.locator("#online").inner_text())
    browser.close()


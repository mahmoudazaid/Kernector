app_name = "shopnova"
app_title = "ShopNova"
app_publisher = "ShopNova Eval"
app_description = "ShopNova fulfillment Ops for Kernector spike 599"
app_email = "shopnova-eval@example.invalid"
app_license = "mit"

app_include_css = ["/assets/shopnova/css/shopnova.css"]
app_include_js = ["/assets/shopnova/js/shopnova.js"]

# Prefer doctype-scoped list JS so SRE counters patch after ERPNext listview_settings.
doctype_list_js = {
    "Stock Reservation Entry": "public/js/sre_list.js",
}

doctype_js = {
    "SN Ops Dashboard": "public/js/ops_dashboard.js",
    "SN Stock Item Ops": "public/js/stock_item_ops.js",
}

# Branding
website_context = {
    "favicon": "/assets/shopnova/images/sn-favicon.png",
    "splash_image": "/assets/shopnova/images/sn-logo.png",
}

fixtures = []

# After migrate / install helpers
after_install = "shopnova.setup.after_install"
after_migrate = "shopnova.setup.after_migrate"

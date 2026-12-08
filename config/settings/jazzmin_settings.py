# Jazzmin
# -----------------------------------------------------------------------------------------------

JAZZMIN_SETTINGS = {
    "site_title": "SPAS Admin",
    "site_header": "SPAS",
    "site_brand": "SPAS",
    # "site_logo": "images/logo_main.png",
    "login_logo": "images/logo.png",
    "login_logo_dark": None,
    "site_logo_classes": "img-circle",
    "theme": "flatly",
    "site_icon": None,
    "welcome_sign": "Welcome to the SPAS",
    "copyright": "SPAS Pvt. Ltd.",
    "search_model": [],
    "user_avatar": None,
    # Links to put along the top menu
    "topmenu_links": [],
    "show_sidebar": True,
    "navigation_expanded": True,
    "hide_apps": [],
    "hide_models": [],
    "order_with_respect_to": ["user"],
    "custom_links": {},
    "usermenu_links": [
        {
            "name": "Support",
            "url": "",
            "new_window": True,
            "icon": "fas fa-life-ring",
        },
    ],
    # for the full list of 5.13.0 free icon classes
    "icons": {
        "auth.Group": "fas fa-users",
        # Custom User module
        "user.User": "fas fa-user",
    },
    # Icons that are used when one is not manually specified
    "default_icon_parents": "fas fa-chevron-circle-right",
    "default_icon_children": "fas fa-circle",
    # Use modals instead of popups
    "related_modal_active": False,
    "custom_css": "css/jazzmin.css",
    "custom_js": "js/jazzmin.js",
    "use_google_fonts_cdn": True,
    "show_breadcrumbs": True,
    "show_ui_builder": False,
    "changeform_format": "horizontal_tabs",
    "changeform_format_overrides": {},
    "language_chooser": False,
}

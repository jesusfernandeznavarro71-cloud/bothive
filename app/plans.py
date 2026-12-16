"""Hosting plans. Resources mirror a classic free bot-hosting ladder."""

PLANS = {
    "free": {
        "key": "free",
        "name": "Free",
        "price_credits": 0,
        "price_label": "0.00\u20ac",
        "ram_mb": 308,
        "disk_mb": 716,
        "cpu": 25,
        "io": 100,
        "databases": 0,
        "backups": 0,
        "max_servers": 1,
        "renewal_days": 4,
        "tagline": "Perfect for getting started and testing your bots.",
        "features": [
            "308 MB RAM",
            "716 MB NVMe storage",
            "25% CPU",
            "Renewal every 4 days",
            "Community support",
        ],
    },
    "starter": {
        "key": "starter",
        "name": "Starter",
        "price_credits": 150,
        "price_label": "1.50\u20ac",
        "ram_mb": 1512,
        "disk_mb": 4096,
        "cpu": 150,
        "io": 100,
        "databases": 1,
        "backups": 2,
        "max_servers": 2,
        "renewal_days": 30,
        "tagline": "Ideal for active server bots that need more resources.",
        "features": [
            "1512 MB RAM",
            "4 GB NVMe storage",
            "150% CPU",
            "1 MariaDB database",
            "2 backups",
        ],
    },
    "pro": {
        "key": "pro",
        "name": "Pro",
        "price_credits": 200,
        "price_label": "2.00\u20ac",
        "ram_mb": 2048,
        "disk_mb": 8192,
        "cpu": 200,
        "io": 100,
        "databases": 2,
        "backups": 3,
        "max_servers": 3,
        "renewal_days": 30,
        "tagline": "For developers who need reliable performance.",
        "features": [
            "2 GB RAM",
            "8 GB NVMe storage",
            "200% CPU",
            "2 MariaDB databases",
            "3 backups",
        ],
    },
    "advanced": {
        "key": "advanced",
        "name": "Advanced",
        "price_credits": 400,
        "price_label": "4.00\u20ac",
        "ram_mb": 4096,
        "disk_mb": 16384,
        "cpu": 300,
        "io": 100,
        "databases": 5,
        "backups": 5,
        "max_servers": 5,
        "renewal_days": 30,
        "tagline": "For professional bots and complex applications.",
        "features": [
            "4 GB RAM",
            "16 GB NVMe storage",
            "300% CPU",
            "5 MariaDB databases",
            "5 backups",
        ],
    },
    "expert": {
        "key": "expert",
        "name": "Expert",
        "price_credits": 600,
        "price_label": "6.00\u20ac",
        "ram_mb": 8192,
        "disk_mb": 32768,
        "cpu": 500,
        "io": 100,
        "databases": 10,
        "backups": 10,
        "max_servers": 10,
        "renewal_days": 30,
        "tagline": "Maximum power for the most demanding bots.",
        "features": [
            "8 GB RAM",
            "32 GB NVMe storage",
            "500% CPU",
            "10 MariaDB databases",
            "10 backups",
        ],
    },
}

PLAN_ORDER = ["free", "starter", "pro", "advanced", "expert"]


def get_plan(key: str) -> dict:
    return PLANS.get(key, PLANS["free"])


def plan_list() -> list[dict]:
    return [PLANS[k] for k in PLAN_ORDER]

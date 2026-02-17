from flask import Flask, render_template_string, request, session, redirect, url_for, flash, send_from_directory
import sqlite3
import os
import base64
import qrcode
import json
import re
import datetime
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = "locatia-secure-secret-2025"

if not os.path.exists('static'):
    os.makedirs('static')

# Create manifest.json for PWA
with open('static/manifest.json', 'w') as f:
    json.dump({
        "name": "Locatia",
        "short_name": "Locatia",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#ffffff",
        "theme_color": "#2563eb",
        "icons": [{
            "src": "/static/icon-192.png",
            "sizes": "192x192",
            "type": "image/png"
        }]
    }, f)

# Create service worker
with open('static/service-worker.js', 'w') as f:
    f.write('''
const CACHE_NAME = 'locatia-v1';
const urlsToCache = [
  '/',
  '/dashboard',
  '/login',
  '/register',
  '/submit_item',
  '/resolve',
  '/rewards',
  '/leaderboard',
  '/community',
  '/alerts',
  '/stats',
  '/static/bootstrap.min.css',
  '/static/bootstrap.bundle.min.js'
];

self.addEventListener('install', event => {
  event.waitUntil(
    caches.open(CACHE_NAME)
      .then(cache => cache.addAll(urlsToCache))
  );
});

self.addEventListener('fetch', event => {
  event.respondWith(
    caches.match(event.request)
      .then(response => response || fetch(event.request))
  );
});
''')


def init_db():
    conn = sqlite3.connect('locatia.db')
    c = conn.cursor()
    c.execute('''
              CREATE TABLE IF NOT EXISTS users
              (
                  id
                  INTEGER
                  PRIMARY
                  KEY
                  AUTOINCREMENT,
                  first_name
                  TEXT
                  NOT
                  NULL,
                  last_name
                  TEXT
                  NOT
                  NULL,
                  email
                  TEXT
                  UNIQUE
                  NOT
                  NULL,
                  password
                  TEXT
                  NOT
                  NULL,
                  campus_id
                  TEXT
                  NOT
                  NULL, -- NEW FIELD
                  guardian_points
                  INTEGER
                  DEFAULT
                  0,
                  is_ambassador
                  BOOLEAN
                  DEFAULT
                  0,    -- NEW FIELD
                  created_at
                  TIMESTAMP
                  DEFAULT
                  CURRENT_TIMESTAMP
              )
              ''')
    c.execute('''
              CREATE TABLE IF NOT EXISTS items
              (
                  id
                  INTEGER
                  PRIMARY
                  KEY
                  AUTOINCREMENT,
                  user_id
                  INTEGER
                  NOT
                  NULL,
                  type
                  TEXT
                  NOT
                  NULL
                  CHECK (
                  type
                  IN
              (
                  'lost',
                  'found'
              )),
                  item_name TEXT NOT NULL,
                  color TEXT NOT NULL,
                  brand TEXT,
                  location TEXT NOT NULL,
                  description TEXT,
                  photo_data TEXT,
                  is_resolved INTEGER DEFAULT 0,
                  resolution_status TEXT DEFAULT "full",
                  emotional_value INTEGER DEFAULT 5,
                  water_damaged BOOLEAN DEFAULT 0, -- NEW FIELD FOR MONSOON MODE
                  created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                  )
              ''')
    c.execute('''
              CREATE TABLE IF NOT EXISTS alerts
              (
                  id
                  INTEGER
                  PRIMARY
                  KEY
                  AUTOINCREMENT,
                  message
                  TEXT
                  NOT
                  NULL,
                  category
                  TEXT
                  NOT
                  NULL, -- 'chai', 'monsoon', 'system'
                  created_at
                  TIMESTAMP
                  DEFAULT
                  CURRENT_TIMESTAMP
              )
              ''')
    conn.commit()
    conn.close()

    # Run auto-expiry on startup
    auto_expire_items()
    generate_chai_alerts()


def auto_expire_items():
    """Auto-archive low-value items after 7 days"""
    conn = sqlite3.connect('locatia.db')
    c = conn.cursor()
    c.execute('''
              DELETE
              FROM items
              WHERE emotional_value < 3
                AND created_at < datetime('now', '-7 days')
              ''')
    conn.commit()
    conn.close()


def generate_chai_alerts():
    """Generate chai break alerts during peak hours"""
    now = datetime.datetime.now()
    current_hour = now.hour

    # Chai break hours: 11am and 4pm
    if current_hour in [10, 11, 15, 16] and now.minute >= 30:
        conn = sqlite3.connect('locatia.db')
        c = conn.cursor()

        # Check if alert already exists for this chai break
        c.execute('''
                  SELECT COUNT(*)
                  FROM alerts
                  WHERE category = 'chai'
                    AND created_at > datetime('now', '-2 hours')
                  ''')
        if c.fetchone()[0] == 0:
            # Generate alert message
            c.execute('SELECT COUNT(*) FROM items WHERE type = "found" AND created_at > datetime("now", "-24 hours")')
            found_count = c.fetchone()[0]
            location = "canteen" if current_hour in [10, 11] else "library"

            if found_count > 0:
                message = f"☕ {found_count} items found near {location} during chai break! Check the Browse Items page."
                c.execute('INSERT INTO alerts (message, category) VALUES (?, ?)', (message, 'chai'))
                conn.commit()

        conn.close()


def is_monsoon_season():
    """Check if current date is during monsoon season (June 1 - Sept 30)"""
    today = datetime.datetime.now().date()
    monsoon_start = datetime.date(today.year, 6, 1)
    monsoon_end = datetime.date(today.year, 9, 30)
    return monsoon_start <= today <= monsoon_end


if not os.path.exists('locatia.db'):
    init_db()
else:
    # Safe migrations for existing DB
    conn = sqlite3.connect('locatia.db')
    c = conn.cursor()
    try:
        c.execute('ALTER TABLE users ADD COLUMN campus_id TEXT NOT NULL DEFAULT "UNKNOWN"')
    except:
        pass
    try:
        c.execute('ALTER TABLE users ADD COLUMN is_ambassador BOOLEAN DEFAULT 0')
    except:
        pass
    try:
        c.execute('ALTER TABLE items ADD COLUMN water_damaged BOOLEAN DEFAULT 0')
    except:
        pass
    try:
        c.execute('ALTER TABLE items ADD COLUMN created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP')
    except:
        pass
    try:
        c.execute('''
                  CREATE TABLE IF NOT EXISTS alerts
                  (
                      id
                      INTEGER
                      PRIMARY
                      KEY
                      AUTOINCREMENT,
                      message
                      TEXT
                      NOT
                      NULL,
                      category
                      TEXT
                      NOT
                      NULL,
                      created_at
                      TIMESTAMP
                      DEFAULT
                      CURRENT_TIMESTAMP
                  )
                  ''')
    except:
        pass
    conn.commit()
    conn.close()
    # Run migrations cleanup
    auto_expire_items()
    generate_chai_alerts()


def generate_qr_code(item_id, item_name, item_type):
    qr_text = f"Locatia Item #{item_id}: {item_type.upper()} - {item_name}"
    qr = qrcode.QRCode(version=1, error_correction=qrcode.constants.ERROR_CORRECT_L, box_size=6, border=2)
    qr.add_data(qr_text)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    filename = f"qr_{item_id}.png"
    img.save(os.path.join('static', filename))
    return filename


def time_ago(timestamp):
    """Convert timestamp to human-readable 'time ago' string"""
    now = datetime.datetime.now()
    diff = now - timestamp

    if diff.days > 5:
        return None  # Auto-expire after 5 days
    elif diff.days > 0:
        return f"{diff.days}d ago"
    elif diff.seconds > 3600:
        return f"{diff.seconds // 3600}h ago"
    elif diff.seconds > 60:
        return f"{diff.seconds // 60}m ago"
    else:
        return "Just now"


def render_page(content, active_page=None):
    is_logged_in = 'user_id' in session
    theme = session.get('theme', 'light')

    flashes = []
    if '_flashes' in session:
        flashes = session.pop('_flashes', [])

    html = f'''<!DOCTYPE html>
<html lang="en" data-bs-theme="{theme}">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Locatia — Campus Lost & Found</title>
    <link rel="manifest" href="/static/manifest.json">
    <meta name="theme-color" content="#2563eb">
    <meta name="apple-mobile-web-app-capable" content="yes">
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap" rel="stylesheet">
    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
    <link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/bootstrap-icons@1.11.3/font/bootstrap-icons.min.css">
    <!-- Chart.js for Stats Page -->
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <style>
        :root {{
            --primary: #2563eb;
            --lost: #dc2626;
            --found: #059669;
            --sidebar-width: 240px;
        }}
        @media (prefers-color-scheme: dark) {{
            :root {{
                color-scheme: dark;
            }}
        }}
        * {{ font-family: 'Inter', sans-serif; }}
        body {{ 
            background-color: #f9fafb; 
            color: #1f2937; 
            margin: 0; 
            padding: 0; 
        }}
        [data-bs-theme="dark"] {{ 
            background-color: #0f172a !important; 
            color: #e2e8f0 !important;  /* LIGHT TEXT IN DARK MODE */
        }}
        [data-bs-theme="dark"] .card {{ 
            background-color: #1e293b !important; 
            border-color: #334155 !important; 
            color: #e2e8f0 !important; 
        }}
        body::before {{
            content: "";
            position: fixed; top: 0; left: 0; width: 100%; height: 100%;
            background-image: 
                radial-gradient(circle at 15% 20%, rgba(37, 99, 235, 0.02) 1px, transparent 1px),
                radial-gradient(circle at 85% 80%, rgba(5, 150, 105, 0.02) 1px, transparent 1px);
            z-index: -1; pointer-events: none;
        }}
        #sidebar {{
            position: fixed; top: 0; left: 0; width: var(--sidebar-width); height: 100vh;
            background: #ffffff; border-right: 1px solid #e2e8f0; padding: 1.5rem 1rem; z-index: 1000;
        }}
        [data-bs-theme="dark"] #sidebar {{
            background: #1e293b; border-right-color: #334155; color: #cbd5e1;
        }}
        #main-content {{
            margin-left: {"var(--sidebar-width)" if is_logged_in else "0"};
            padding: 1.5rem; min-height: 100vh;
        }}
        @media (max-width: 768px) {{
            #sidebar {{ display: none; }}
            #main-content {{ margin-left: 0; }}
        }}
        .logo-placeholder {{
            width: 36px; height: 36px;
            background: var(--primary);
            border-radius: 8px;
            display: flex; align-items: center;
            justify-content: center;
            color: white;
            font-weight: bold;
        }}
        .btn {{ transition: all 0.2s; font-weight: 500; border: none; box-shadow: 0 2px 4px rgba(0,0,0,0.08); }}
        .btn:hover {{ transform: translateY(-2px); box-shadow: 0 4px 8px rgba(0,0,0,0.12); }}
        [data-bs-theme="dark"] .btn {{
            border: 1px solid rgba(255,255,255,0.1) !important;
        }}
        .btn-primary {{ background: var(--primary); }}
        .btn-danger {{ background: var(--lost); }}
        .btn-success {{ background: var(--found); }}
        .card {{ border-radius: 12px; border: 1px solid #e2e8f0; box-shadow: 0 2px 6px rgba(0,0,0,0.05); }}
        .item-card {{ opacity: 0; transform: translateY(10px); animation: fadeIn 0.4s forwards; }}
        @keyframes fadeIn {{ to {{ opacity: 1; transform: translateY(0); }} }}
        .filter-tabs {{ display: flex; gap: 0.5rem; margin: 1rem 0; justify-content: center; flex-wrap: wrap; }}
        .empty-state {{ text-align: center; padding: 2rem; color: #64748b; }}
        footer {{ margin-top: 3rem; text-align: center; font-size: 0.875rem; color: #64748b; }}
        [data-bs-theme="dark"] footer {{ color: #94a3b8; }}
        .photo-preview {{ max-width: 100%; max-height: 150px; margin-top: 8px; border-radius: 8px; }}
        .ambassador-badge {{
            background: linear-gradient(45deg, #fbbf24, #f59e0b);
            color: #78350f;
            font-weight: bold;
            padding: 0.1rem 0.5rem;
            border-radius: 10px;
            font-size: 0.8rem;
            display: inline-block;
            margin-left: 0.5rem;
        }}
        .alert-item {{
            border-left: 3px solid #2563eb;
            padding: 0.75rem;
            margin-bottom: 0.5rem;
            border-radius: 0 4px 4px 0;
        }}
        [data-bs-theme="dark"] .alert-item {{
            border-color: #3b82f6;
        }}
        .monsoon-badge {{
            background: #38bdf8;
            color: #083344;
            font-weight: bold;
        }}

        /* Landing Page Styles */
        .hero-section {{
            background: linear-gradient(135deg, #f0f4ff 0%, #e6f0ff 50%, #d9e8ff 100%);
            padding: 5rem 2rem;
            text-align: center;
            border-bottom: 1px solid #e2e8f0;
            position: relative;
            z-index: 2;
        }}
        .hero-title {{
            font-size: 2.5rem;
            font-weight: 700;
            line-height: 1.2;
            color: #1e293b;
            margin: 1rem 0;
            animation: fadeInUp 0.8s ease-out;
        }}
        .hero-subtitle {{
            font-size: 1.25rem;
            color: #64748b;
            max-width: 600px;
            margin: 0 auto 2rem;
            animation: fadeInUp 0.8s ease-out 0.2s both;
        }}
        .live-update-badge {{
            background: #dbeafe;
            color: #2563eb;
            font-size: 0.75rem;
            font-weight: 600;
            padding: 0.25rem 0.75rem;
            border-radius: 50px;
            display: inline-flex;
            align-items: center;
            gap: 0.5rem;
            animation: pulse 2s cubic-bezier(0.4, 0, 0.6, 1) infinite;
        }}
        .live-update-badge::before {{
            content: "•";
            color: #2563eb;
            font-weight: bold;
        }}
        .hero-highlight {{
            background: linear-gradient(to right, #2563eb, #7c3aed);
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            display: inline;
            animation: glow 2s ease-in-out infinite alternate;
        }}
        .trust-badges {{
            display: flex;
            justify-content: center;
            gap: 2rem;
            margin-top: 3rem;
            padding: 1.5rem 0;
            border-top: 1px solid #e2e8f0;
            flex-wrap: wrap;
        }}
        .badge-item {{
            display: flex;
            align-items: center;
            gap: 0.5rem;
            font-size: 0.875rem;
            color: #475569;
        }}
        .badge-icon {{
            width: 20px;
            height: 20px;
            display: flex;
            align-items: center;
            justify-content: center;
            color: #2563eb;
            font-size: 1.1rem;
        }}
        .nav-link {{
            color: #475569;
            font-weight: 500;
            padding: 0.5rem 1rem;
            border-radius: 4px;
            transition: color 0.2s;
        }}
        [data-bs-theme="dark"] .nav-link {{
            color: #cbd5e1;
        }}
        .nav-link:hover {{
            color: #1e293b;
            background: #f1f5f9;
        }}
        [data-bs-theme="dark"] .nav-link:hover {{
            color: #e2e8f0;
            background: #334155;
        }}
        .contact-support {{
            background: white;
            border: 1px solid #cbd5e1;
            border-radius: 50px;
            padding: 0.5rem 1.5rem;
            font-weight: 500;
            color: #1e293b;
            transition: all 0.2s;
        }}
        [data-bs-theme="dark"] .contact-support {{
            background: #334155;
            border-color: #475569;
            color: #cbd5e1;
        }}
        .contact-support:hover {{
            background: #f1f5f9;
            border-color: #94a3b8;
        }}
        [data-bs-theme="dark"] .contact-support:hover {{
            background: #475569;
            border-color: #64748b;
        }}
        .cta-buttons {{
            display: flex;
            justify-content: center;
            gap: 1rem;
            margin-top: 2rem;
            flex-wrap: wrap;
        }}
        .cta-btn {{
            background: #2563eb;
            color: white;
            border: none;
            border-radius: 50px;
            padding: 0.75rem 1.5rem;
            font-weight: 600;
            font-size: 1rem;
            box-shadow: 0 4px 8px rgba(37, 99, 235, 0.2);
            transition: all 0.2s ease;
        }}
        .cta-btn:hover {{
            background: #1d4ed8;
            transform: translateY(-2px);
            box-shadow: 0 6px 12px rgba(37, 99, 235, 0.3);
        }}
        .cta-btn-outline {{
            background: white;
            color: #2563eb;
            border: 2px solid #2563eb;
            border-radius: 50px;
            padding: 0.75rem 1.5rem;
            font-weight: 600;
            font-size: 1rem;
            box-shadow: 0 2px 4px rgba(37, 99, 235, 0.1);
            transition: all 0.2s ease;
        }}
        [data-bs-theme="dark"] .cta-btn-outline {{
            background: #1e293b;
            color: #93c5fd;
            border-color: #93c5fd;
        }}
        .cta-btn-outline:hover {{
            background: #dbeafe;
            color: #1d4ed8;
            transform: translateY(-2px);
            box-shadow: 0 4px 8px rgba(37, 99, 235, 0.2);
        }}
        [data-bs-theme="dark"] .cta-btn-outline:hover {{
            background: #334155;
            color: #bfdbfe;
        }}

        /* Floating Magnifying Glass Background */
        #emoji-background {{
            position: fixed;
            top: 0;
            left: 0;
            width: 100%;
            height: 100%;
            pointer-events: none;
            z-index: -1;
        }}
        .magnifying-glass {{
            position: absolute;
            font-size: 1.8vmin;
            opacity: 0.4;
            user-select: none;
            transition: transform 0.3s ease;
            filter: drop-shadow(0 0 2px rgba(37, 99, 235, 0.3));
        }}
        @media (max-width: 768px) {{
            .magnifying-glass {{
                font-size: 2.5vmin;
            }}
        }}

        @keyframes fadeInUp {{
            from {{
                opacity: 0;
                transform: translateY(20px);
            }}
            to {{
                opacity: 1;
                transform: translateY(0);
            }}
        }}
        @keyframes pulse {{
            0% {{ box-shadow: 0 0 0 0 rgba(37, 99, 235, 0.7); }}
            70% {{ box-shadow: 0 0 0 10px rgba(37, 99, 235, 0);
            }}
            100% {{ box-shadow: 0 0 0 0 rgba(37, 99, 235, 0); }}
        }}
        @keyframes glow {{
            from {{ filter: drop-shadow(0 0 2px #2563eb); }}
            to {{ filter: drop-shadow(0 0 8px #7c3aed); }}
        }}
    </style>
</head>
<body>
<!-- Floating Magnifying Glass Background (only on landing page) -->
<div id="emoji-background" style="display: {'block' if not is_logged_in else 'none'};"></div>
'''

    # Sidebar (only if logged in)
    if is_logged_in:
        html += f'''
        <div id="sidebar">
            <div class="logo-header d-flex align-items-center gap-2 mb-4">
                <div class="logo-placeholder">L</div>
                <h4 class="mb-0">Locatia</h4>
            </div>
            <div class="nav flex-column">
                <a class="nav-link {'active' if active_page == 'dashboard' else ''}" href="/dashboard">
                    <i class="bi bi-grid me-2"></i> Dashboard
                </a>
                <a class="nav-link" href="#" onclick="openReportModal('lost'); return false;">
                    <i class="bi bi-search me-2"></i> Report Lost
                </a>
                <a class="nav-link" href="#" onclick="openReportModal('found'); return false;">
                    <i class="bi bi-plus-circle me-2"></i> Report Found
                </a>
                <a class="nav-link {'active' if active_page == 'items' else ''}" href="/items">
                    <i class="bi bi-search me-2"></i> Browse Items
                </a>
                <a class="nav-link {'active' if active_page == 'rewards' else ''}" href="/rewards">
                    <i class="bi bi-trophy me-2"></i> Rewards
                </a>
                <a class="nav-link {'active' if active_page == 'leaderboard' else ''}" href="/leaderboard">
                    <i class="bi bi-award me-2"></i> Leaderboard
                </a>
                <a class="nav-link {'active' if active_page == 'community' else ''}" href="/community">
                    <i class="bi bi-people me-2"></i> Community
                </a>
                <a class="nav-link {'active' if active_page == 'alerts' else ''}" href="/alerts">
                    <i class="bi bi-bell me-2"></i> Alerts
                </a>
                <a class="nav-link {'active' if active_page == 'stats' else ''}" href="/stats">
                    <i class="bi bi-bar-chart me-2"></i> Stats
                </a>
            </div>
            <div class="mt-auto pt-3 border-top" style="margin-top: 2rem;">
                <button class="btn btn-sm w-100 mb-2" id="theme-toggle">
                    <i class="bi bi-{'sun' if theme == 'dark' else 'moon'}"></i> {'Light' if theme == 'dark' else 'Dark'} Mode
                </button>
                <a href="/logout" class="btn btn-outline-secondary btn-sm w-100">Logout</a>
            </div>
        </div>'''

    html += '<div id="main-content">'

    # Flash messages
    for msg in flashes:
        html += f'''
        <div class="alert alert-info alert-dismissible fade show" role="alert">
            {msg}
            <button type="button" class="btn-close" data-bs-dismiss="alert"></button>
        </div>'''

    # Homepage header (when logged out)
    if not is_logged_in:
        html += '''
        <!-- Header -->
        <nav class="navbar navbar-expand-lg bg-white shadow-sm">
            <div class="container">
                <a class="navbar-brand d-flex align-items-center" href="/">
                    <div class="logo-placeholder me-2">L</div>
                    <span class="fs-5 fw-bold">Locatia</span>
                </a>
                <button class="navbar-toggler" type="button" data-bs-toggle="collapse" data-bs-target="#navbarNav">
                    <span class="navbar-toggler-icon"></span>
                </button>
                <div class="collapse navbar-collapse" id="navbarNav">
                    <ul class="navbar-nav ms-auto">
                        <li class="nav-item"><a class="nav-link" href="#">Features</a></li>
                        <li class="nav-item"><a class="nav-link" href="#">Community</a></li>
                        <li class="nav-item"><a class="nav-link" href="#">Safety</a></li>
                        <li class="nav-item">
                            <a class="contact-support" href="#">Contact Support</a>
                        </li>
                    </ul>
                </div>
            </div>
        </nav>

        <!-- Hero Section -->
        <section class="hero-section">
            <div class="container">
                <div class="live-update-badge mb-3">LIVE CAMPUS UPDATES</div>
                <h1 class="hero-title">
                    Lost something?<br>
                    <span class="hero-highlight">Find it fast.</span>
                </h1>
                <p class="hero-subtitle">
                    Locatia is the intelligent campus recovery network. Connect with your community to reunite with your lost belongings in record time.
                </p>
                <div class="cta-buttons">
                    <a href="/login" class="cta-btn">Login</a>
                    <a href="/register" class="cta-btn-outline">Register</a>
                    <a href="/stats" class="cta-btn-outline">📊 Public Stats</a>
                </div>
            </div>
        </section>

        <!-- Trust Badges -->
        <div class="trust-badges">
            <div class="badge-item">
                <div class="badge-icon">🔐</div> Verified Handoffs
            </div>
            <div class="badge-item">
                <div class="badge-icon">⏱️</div> Real-time Alerts
            </div>
            <div class="badge-item">
                <div class="badge-icon">📍</div> Campus Security Verified
            </div>
        </div>
        '''

    # Main content
    html += content

    if is_logged_in:
        html += '<footer><p>Locatia &copy; 2025 — Campus Lost & Found Tracker</p></footer>'

    html += '''
    </div>

    <!-- Modals -->
    <div class="modal fade" id="reportModal" tabindex="-1">
        <div class="modal-dialog modal-dialog-centered">
            <div class="modal-content">
                <div class="modal-header">
                    <h5 class="modal-title" id="reportModalLabel">Report Item</h5>
                    <button type="button" class="btn-close" data-bs-dismiss="modal"></button>
                </div>
                <div class="modal-body" id="reportModalBody"></div>
            </div>
        </div>
    </div>

    <div class="modal fade" id="qrModal" tabindex="-1">
        <div class="modal-dialog">
            <div class="modal-content">
                <div class="modal-header">
                    <h5 class="modal-title">Item QR Code</h5>
                    <button type="button" class="btn-close" data-bs-dismiss="modal"></button>
                </div>
                <div class="modal-body text-center">
                    <img id="qrModalImg" src="" style="max-width:100%; border-radius: 8px;">
                    <p class="mt-2"><small>Attach this QR to your item!</small></p>
                </div>
            </div>
        </div>
    </div>

    <div class="modal fade" id="resolveModal" tabindex="-1">
        <div class="modal-dialog">
            <div class="modal-content">
                <div class="modal-header">
                    <h5 class="modal-title">Resolve Item</h5>
                    <button type="button" class="btn-close" data-bs-dismiss="modal"></button>
                </div>
                <form method="POST" id="resolveForm">
                    <div class="modal-body">
                        <div class="mb-3">
                            <label class="form-label">Resolution Type</label>
                            <div class="form-check">
                                <input class="form-check-input" type="radio" name="type" id="full" value="full" checked>
                                <label class="form-check-label" for="full">Fully Resolved</label>
                            </div>
                            <div class="form-check">
                                <input class="form-check-input" type="radio" name="type" id="partial" value="partial">
                                <label class="form-check-label" for="partial">Partially Resolved (e.g., one AirPod)</label>
                            </div>
                        </div>
                        <div class="mb-3">
                            <label class="form-label">Notes (optional)</label>
                            <textarea class="form-control" name="notes" rows="2"></textarea>
                        </div>
                    </div>
                    <div class="modal-footer">
                        <button type="button" class="btn btn-secondary" data-bs-dismiss="modal">Cancel</button>
                        <button type="submit" class="btn btn-primary">Confirm Resolution</button>
                    </div>
                </form>
            </div>
        </div>
    </div>

    <script src="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/js/bootstrap.bundle.min.js"></script>
    <script>
        // Service Worker Registration
        if ('serviceWorker' in navigator) {
            window.addEventListener('load', () => {
                navigator.serviceWorker.register('/static/service-worker.js');
            });
        }

        // Theme toggle with iOS repaint fix
        document.getElementById('theme-toggle')?.addEventListener('click', () => {
            const current = document.documentElement.getAttribute('data-bs-theme');
            const newTheme = current === 'dark' ? 'light' : 'dark';

            // Force repaint for iOS Safari
            document.documentElement.style.display = 'none';
            document.documentElement.setAttribute('data-bs-theme', newTheme);
            setTimeout(() => {
                document.documentElement.style.display = '';
            }, 1);

            fetch('/toggle_theme?theme=' + newTheme);
        });

        // Report Modal
        function openReportModal(type) {
            const title = type === 'lost' ? 'Report a Lost Item' : 'Report a Found Item';
            const colorClass = type === 'lost' ? 'btn-danger' : 'btn-success';
            document.getElementById('reportModalLabel').textContent = title;
            let extraContent = '';
            if (type === 'found') {
                extraContent = `
                <div class="alert alert-light border mb-3">
                    <i class="bi bi-stars me-1"></i> <strong>Good Samaritan Alert!</strong><br>
                    Report items to earn <strong>Guardian Points</strong> → climb the Leaderboard & unlock campus rewards!
                </div>
                `;
            }

            // Monsoon mode water damage toggle
            const isMonsoon = ''' + ('true' if is_monsoon_season() else 'false') + ''';
            let monsoonContent = '';
            if (type === 'lost' && isMonsoon) {
                monsoonContent = `
                <div class="mb-3 form-check">
                    <input type="checkbox" class="form-check-input" id="waterDamaged" name="water_damaged" value="1">
                    <label class="form-check-label" for="waterDamaged">💧 Water damaged item?</label>
                </div>
                `;
            }

            document.getElementById('reportModalBody').innerHTML = `
                ${extraContent}
                <form method="post" action="/submit_item" enctype="multipart/form-data" id="reportForm">
                    <input type="hidden" name="type" value="${type}">
                    <div class="mb-3">
                        <label class="form-label">Item Name *</label>
                        <input class="form-control" name="name" placeholder="e.g., Wallet, Water Bottle" required>
                    </div>
                    <div class="mb-3">
                        <label class="form-label">Color *</label>
                        <input class="form-control" name="color" placeholder="e.g., Black, Blue" required>
                    </div>
                    <div class="mb-3">
                        <label class="form-label">Brand (optional)</label>
                        <input class="form-control" name="brand" placeholder="e.g., Nike, Dell">
                    </div>
                    <div class="mb-3">
                        <label class="form-label">Location *</label>
                        <input class="form-control" name="location" placeholder="e.g., Library Room 205, Cafeteria" required>
                    </div>
                    <div class="mb-3">
                        <label class="form-label">Description (optional)</label>
                        <textarea class="form-control" name="desc" placeholder="e.g., Has student ID inside" rows="2"></textarea>
                    </div>
                    ${monsoonContent}
                    <div class="mb-3">
                        <label class="form-label">Emotional Value *</label>
                        <input type="range" name="emotional_value" min="1" max="10" value="5" class="form-range" oninput="this.nextElementSibling.value = this.value">
                        <output class="form-label">5</output>
                        <small class="text-muted">1 (Not important) — 10 (Critical)</small>
                    </div>
                    <div class="mb-3">
                        <label class="form-label">Photo (optional)</label>
                        <input type="file" name="photo" accept="image/*" class="form-control" onchange="previewPhoto(this)">
                        <img id="photoPreview" style="display:none; max-width:100%; margin-top:8px; border-radius: 8px;">
                    </div>
                    <div class="d-flex justify-content-end gap-2">
                        <button type="button" class="btn btn-secondary" data-bs-dismiss="modal">Cancel</button>
                        <button type="submit" class="btn ${colorClass}" id="submitBtn">
                            Submit ${type === 'lost' ? 'Lost' : 'Found'} Item
                        </button>
                    </div>
                </form>
            `;
            document.getElementById('reportForm').onsubmit = function() {
                const btn = document.getElementById('submitBtn');
                btn.disabled = true;
                btn.innerHTML = '<span class="spinner-border spinner-border-sm me-2"></span> Submitting...';
            };
            new bootstrap.Modal(document.getElementById('reportModal')).show();
        }

        function previewPhoto(input) {
            if (input.files?.[0]) {
                const reader = new FileReader();
                reader.onload = e => {
                    document.getElementById('photoPreview').src = e.target.result;
                    document.getElementById('photoPreview').style.display = 'block';
                };
                reader.readAsDataURL(input.files[0]);
            }
        }

        function showQrModal(src) {
            document.getElementById('qrModalImg').src = src;
            new bootstrap.Modal(document.getElementById('qrModal')).show();
        }

        function confirmResolve(itemId) {
            document.getElementById('resolveForm').action = '/resolve/' + itemId;
            new bootstrap.Modal(document.getElementById('resolveModal')).show();
        }

        function filterItems(type) {
            document.querySelectorAll('.item-card').forEach(card => {
                card.style.display = (type === 'all' || card.dataset.type === type) ? 'block' : 'none';
            });
        }

        const searchBox = document.getElementById('searchBox');
        if (searchBox) {
            let t;
            searchBox.addEventListener('input', () => {
                clearTimeout(t);
                t = setTimeout(() => {
                    const term = searchBox.value.toLowerCase();
                    document.querySelectorAll('.item-card').forEach(card => {
                        const text = card.dataset.searchText.toLowerCase();
                        const match = text.includes(term);
                        card.style.opacity = match ? '1' : '0.5';
                    });
                }, 150);
            });
        }

        // Floating Magnifying Glass Animation (FIXED: persistent + restarts on visibility)
        document.addEventListener('DOMContentLoaded', () => {
            const emojiContainer = document.getElementById('emoji-background');
            if (!emojiContainer) return;

            const emojis = [];
            const emojiCount = 30;
            const repelDistance = 100;
            const maxSpeed = 0.5;
            let animationId = null;

            function createEmojis() {
                emojis.length = 0;
                emojiContainer.innerHTML = '';
                for (let i = 0; i < emojiCount; i++) {
                    const emoji = document.createElement('div');
                    emoji.className = 'magnifying-glass';
                    emoji.textContent = '🔍';
                    emoji.style.left = `${Math.random() * 100}%`;
                    emoji.style.top = `${Math.random() * 100}%`;
                    emoji.dataset.vx = (Math.random() - 0.5) * maxSpeed;
                    emoji.dataset.vy = (Math.random() - 0.5) * maxSpeed;
                    emojiContainer.appendChild(emoji);
                    emojis.push(emoji);
                }
            }

            let mouseX = 0, mouseY = 0;
            let lastMove = 0;

            document.addEventListener('mousemove', (e) => {
                const now = Date.now();
                if (now - lastMove > 50) {
                    mouseX = e.clientX;
                    mouseY = e.clientY;
                    lastMove = now;
                }
            });

            function animate() {
                const containerRect = emojiContainer.getBoundingClientRect();

                emojis.forEach(emoji => {
                    let x = parseFloat(emoji.style.left) || 0;
                    let y = parseFloat(emoji.style.top) || 0;
                    let vx = parseFloat(emoji.dataset.vx);
                    let vy = parseFloat(emoji.dataset.vy);

                    const dx = mouseX - (containerRect.left + x);
                    const dy = mouseY - (containerRect.top + y);
                    const distance = Math.sqrt(dx * dx + dy * dy);

                    if (distance < repelDistance && distance > 0) {
                        const force = (repelDistance - distance) / repelDistance;
                        vx += (dx / distance) * force * 0.05;
                        vy += (dy / distance) * force * 0.05;
                    }

                    vx *= 0.98;
                    vy *= 0.98;
                    x += vx;
                    y += vy;

                    if (x < 0) x = 100;
                    if (x > 100) x = 0;
                    if (y < 0) y = 100;
                    if (y > 100) y = 0;

                    emoji.style.left = `${x}%`;
                    emoji.style.top = `${y}%`;
                    emoji.dataset.vx = vx;
                    emoji.dataset.vy = vy;
                });

                animationId = requestAnimationFrame(animate);
            }

            // Initialize
            createEmojis();
            animate();

            // Restart on tab focus
            document.addEventListener('visibilitychange', () => {
                if (animationId) cancelAnimationFrame(animationId);
                if (!document.hidden) {
                    createEmojis();
                    animate();
                }
            });

            // Handle window resize
            window.addEventListener('resize', () => {
                createEmojis();
            });
        });
    </script>
</body>
</html>'''
    return html


@app.route('/toggle_theme')
def toggle_theme():
    theme = request.args.get('theme', 'light')
    session['theme'] = theme
    return '', 204


@app.route('/')
def index():
    if 'user_id' in session:
        return redirect('/dashboard')
    return render_page("")


@app.route('/register', methods=['GET', 'POST'])
def register():
    if 'user_id' in session:
        return redirect('/dashboard')
    if request.method == 'POST':
        first = request.form['first'].strip()
        last = request.form['last'].strip()
        email = request.form['email'].strip().lower()
        password = request.form['password']
        confirm = request.form['confirm']
        campus_id = request.form['campus_id'].strip().upper()

        # Validate campus ID format (Indian universities: 21BCS1234)
        if not re.match(r'^\d{2}[A-Z]{3}\d{4}$', campus_id):
            session['_flashes'] = ["Invalid Campus ID format. Example: 21BCS1234"]
            return redirect('/register')

        if not all([first, last, email, password, confirm, campus_id]):
            session['_flashes'] = ["All fields are required."]
        elif password != confirm:
            session['_flashes'] = ["Passwords do not match."]
        elif len(password) < 6:
            session['_flashes'] = ["Password must be at least 6 characters."]
        else:
            try:
                conn = sqlite3.connect('locatia.db')
                c = conn.cursor()
                c.execute('''
                          INSERT INTO users (first_name, last_name, email, password, campus_id)
                          VALUES (?, ?, ?, ?, ?)
                          ''', (first, last, email, generate_password_hash(password), campus_id))
                conn.commit()
                conn.close()
                session['_flashes'] = ["✅ Account created! Please log in."]
                return redirect('/login')
            except sqlite3.IntegrityError:
                session['_flashes'] = ["⚠️ Email or Campus ID already registered."]
        return redirect('/register')

    content = '''
    <div class="row justify-content-center">
        <div class="col-md-6">
            <div class="card">
                <div class="card-header"><h3 class="text-center">Register</h3></div>
                <div class="card-body">
                    <form method="post">
                        <div class="mb-3">
                            <label class="form-label">First Name *</label>
                            <input class="form-control" name="first" placeholder="e.g., Raj" required>
                        </div>
                        <div class="mb-3">
                            <label class="form-label">Last Name *</label>
                            <input class="form-control" name="last" placeholder="e.g., Sharma" required>
                        </div>
                        <div class="mb-3">
                            <label class="form-label">Campus ID * (e.g., 21BCS1234)</label>
                            <input class="form-control" name="campus_id" placeholder="21BCS1234" required>
                            <small class="text-muted">Format: 2 digits + 3 letters + 4 digits</small>
                        </div>
                        <div class="mb-3">
                            <label class="form-label">Email (Campus Email) *</label>
                            <input class="form-control" name="email" type="email" placeholder="e.g., raj.sharma@campus.ac.in" required>
                        </div>
                        <div class="mb-3">
                            <label class="form-label">Password (min 6 chars) *</label>
                            <input class="form-control" name="password" type="password" required>
                        </div>
                        <div class="mb-3">
                            <label class="form-label">Confirm Password *</label>
                            <input class="form-control" name="confirm" type="password" required>
                        </div>
                        <button type="submit" class="btn btn-primary w-100">Sign Up</button>
                    </form>
                    <div class="text-center mt-3"><a href="/login">Already have an account?</a></div>
                </div>
            </div>
        </div>
    </div>
    '''
    return render_page(content)


@app.route('/login', methods=['GET', 'POST'])
def login():
    if 'user_id' in session:
        return redirect('/dashboard')
    if request.method == 'POST':
        email = request.form['email'].strip().lower()
        password = request.form['password']
        conn = sqlite3.connect('locatia.db')
        c = conn.cursor()
        c.execute('SELECT id, password FROM users WHERE email = ?', (email,))
        user = c.fetchone()
        conn.close()
        if user and check_password_hash(user[1], password):
            session['user_id'] = user[0]
            session['_flashes'] = ["👋 Welcome back!"]
            return redirect('/dashboard')
        session['_flashes'] = ["❌ Invalid email or password."]
        return redirect('/login')

    content = '''
    <div class="row justify-content-center">
        <div class="col-md-6">
            <div class="card">
                <div class="card-header"><h3 class="text-center">Login</h3></div>
                <div class="card-body">
                    <form method="post">
                        <div class="mb-3">
                            <label class="form-label">Email (Campus Email) *</label>
                            <input class="form-control" name="email" type="email" placeholder="e.g., raj.sharma@campus.ac.in" required>
                        </div>
                        <div class="mb-3">
                            <label class="form-label">Password *</label>
                            <input class="form-control" name="password" type="password" required>
                        </div>
                        <button type="submit" class="btn btn-success w-100">Login</button>
                    </form>
                    <div class="text-center mt-3"><a href="/register">Need an account?</a></div>
                </div>
            </div>
        </div>
    </div>
    '''
    return render_page(content)


@app.route('/dashboard')
def dashboard():
    if 'user_id' not in session:
        return redirect('/login')
    user_id = session['user_id']
    conn = sqlite3.connect('locatia.db')
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    c.execute('SELECT * FROM items WHERE user_id = ? ORDER BY id DESC', (user_id,))
    items = c.fetchall()
    conn.close()

    # Generate QR codes
    qr_files = {}
    for item in items:
        qr_files[item['id']] = generate_qr_code(item['id'], item['item_name'], item['type'])

    if not items:
        items_html = '''
        <div class="empty-state">
            <i class="bi bi-inbox fs-1 text-muted"></i>
            <p class="mt-2">No items reported yet.</p>
            <button class="btn btn-primary mt-2" onclick="openReportModal('lost')">Report a Lost Item</button>
        </div>
        '''
    else:
        cards = []
        for item in items:
            is_resolved = item['is_resolved']
            photo_html = f'<img src="data:image/jpeg;base64,{item["photo_data"]}" class="photo-preview">' if item[
                "photo_data"] else ''
            resolve_btn = f'<button class="btn btn-sm btn-outline-secondary ms-3 flex-shrink-0" onclick="confirmResolve({item["id"]})">Resolve</button>' if not is_resolved else ''
            badge_class = "bg-danger" if item["type"] == "lost" else "bg-success"
            resolved_badge = f'<span class="badge bg-secondary">{item["resolution_status"].upper()}</span>' if is_resolved else ''
            emotional_badge = f'<span class="badge bg-warning">Value: {item["emotional_value"]}/10</span>' if item[
                                                                                                                  "emotional_value"] > 7 else ''
            water_badge = '<span class="badge bg-info text-dark">💧 Water Damaged</span>' if item['water_damaged'] else ''

            card = f'''
            <div class="card item-card mb-3" data-type="{item['type']}" 
                 data-search-text="{item['item_name']} {item['color']} {item['location']} {item['description'] or ''} {item['brand'] or ''}">
                <div class="card-body">
                    <div class="d-flex justify-content-between align-items-start">
                        <div style="flex:1;">
                            <span class="badge {badge_class}">{item['type'].upper()}</span> {resolved_badge} {emotional_badge} {water_badge}
                            <h5 class="mt-1">{item['item_name']} <small class="text-muted">({item['color']})</small></h5>
                            <div class="mt-2 d-inline-block" style="cursor:pointer" 
                                 onclick="showQrModal('/static/{qr_files[item['id']]}')">
                                <img src="/static/{qr_files[item['id']]}" style="max-width:80px; border-radius:6px;">
                            </div>
                            {photo_html}
                            <p class="mt-2 mb-0">
                                📍 <strong>{item['location']}</strong><br>
                                {f'🏷️ {item["brand"]}<br>' if item["brand"] else ''}
                                {f'📝 {item["description"]}' if item["description"] else ''}
                            </p>
                        </div>
                        {resolve_btn}
                    </div>
                </div>
            </div>
            '''
            cards.append(card)
        items_html = ''.join(cards)

    content = f'''
    <h2>Dashboard</h2>
    <input type="text" id="searchBox" class="form-control mb-3" placeholder="🔍 Search items (name, color, location)...">
    <div class="filter-tabs">
        <button class="btn btn-outline-primary" onclick="filterItems('all')">All</button>
        <button class="btn btn-outline-danger" onclick="filterItems('lost')">Lost</button>
        <button class="btn btn-outline-success" onclick="filterItems('found')">Found</button>
    </div>
    <div id="itemsContainer">{items_html}</div>
    '''
    return render_page(content, active_page='dashboard')


@app.route('/items')
def public_items():
    conn = sqlite3.connect('locatia.db')
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    c.execute('SELECT * FROM items WHERE is_resolved = 0 ORDER BY id DESC')
    items = c.fetchall()
    conn.close()

    if not items:
        items_html = '''
        <div class="empty-state">
            <i class="bi bi-inbox fs-1 text-muted"></i>
            <p class="mt-2">No active lost or found items yet.</p>
        </div>
        '''
    else:
        cards = []
        for item in items:
            photo_html = f'<img src="data:image/jpeg;base64,{item["photo_data"]}" class="photo-preview">' if item[
                "photo_data"] else ''
            action_text = "I Found This" if item["type"] == "lost" else "This is Mine"
            btn_class = "btn-outline-success" if item["type"] == "lost" else "btn-outline-primary"
            emotional_badge = f'<span class="badge bg-warning">High Value</span>' if item["emotional_value"] > 7 else ''
            water_badge = '<span class="badge bg-info text-dark">💧 Water Damaged</span>' if item['water_damaged'] else ''

            card = f'''
            <div class="card item-card mb-3" data-type="{item['type']}" 
                 data-search-text="{item['item_name']} {item['color']} {item['location']} {item['description'] or ''} {item['brand'] or ''}">
                <div class="card-body">
                    <div class="d-flex justify-content-between align-items-start">
                        <div style="flex:1;">
                            <span class="badge {'bg-danger' if item['type'] == 'lost' else 'bg-success'}">{item['type'].upper()}</span> {emotional_badge} {water_badge}
                            <h5 class="mt-1">{item['item_name']} <small class="text-muted">({item['color']})</small></h5>
                            {photo_html}
                            <p class="mt-2 mb-0">
                                📍 <strong>{item['location']}</strong><br>
                                {f'🏷️ {item["brand"]}<br>' if item["brand"] else ''}
                                {f'📝 {item["description"]}' if item["description"] else ''}
                            </p>
                        </div>
                        <button class="btn btn-sm {btn_class} ms-3 flex-shrink-0"
                                onclick="confirmResolve({item['id']})">
                            {action_text}
                        </button>
                    </div>
                </div>
            </div>
            '''
            cards.append(card)
        items_html = ''.join(cards)

    content = f'''
    <h2>🔍 Browse Items</h2>
    <p class="text-muted mb-3">See lost or found items reported by others. Help reunite them!</p>
    <input type="text" id="searchBox" class="form-control mb-3" placeholder="Search by name, color, or location...">
    <div class="filter-tabs">
        <button class="btn btn-outline-primary" onclick="filterItems('all')">All</button>
        <button class="btn btn-outline-danger" onclick="filterItems('lost')">Lost</button>
        <button class="btn btn-outline-success" onclick="filterItems('found')">Found</button>
    </div>
    <div id="itemsContainer">{items_html}</div>
    '''
    return render_page(content, active_page='items')


@app.route('/submit_item', methods=['POST'])
def submit_item():
    if 'user_id' not in session:
        return redirect('/login')
    user_id = session['user_id']
    item_type = request.form['type']
    name = request.form['name'].strip()
    color = request.form['color'].strip()
    brand = request.form.get('brand', '').strip()
    location = request.form['location'].strip()
    desc = request.form.get('desc', '').strip()
    emotional_value = request.form.get('emotional_value', '5').strip()
    water_damaged = request.form.get('water_damaged', '0')  # 1 if checked, 0 otherwise

    if not all([name, color, location]):
        session['_flashes'] = ["Item name, color, and location are required."]
        return redirect('/dashboard')

    photo_data = None
    if 'photo' in request.files:
        photo = request.files['photo']
        if photo and photo.filename:
            try:
                photo_data = base64.b64encode(photo.read()).decode('utf-8')
            except:
                pass

    conn = sqlite3.connect('locatia.db')
    c = conn.cursor()

    c.execute('''
              INSERT INTO items (user_id, type, item_name, color, brand, location, description, photo_data,
                                 emotional_value, water_damaged)
              VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
              ''', (user_id, item_type, name, color, brand, location, desc, photo_data, int(emotional_value),
                    int(water_damaged)))
    item_id = c.lastrowid
    conn.commit()
    conn.close()

    generate_qr_code(item_id, name, item_type)

    if item_type == "lost":
        session['_flashes'] = [f"✅ Lost item reported successfully!"]
    else:
        session['_flashes'] = [f"✅ Found item reported successfully! Help reunite it with its owner."]

    return redirect('/dashboard')


@app.route('/resolve/<int:item_id>', methods=['POST'])
def resolve_item(item_id):
    if 'user_id' not in session:
        return redirect('/login')

    resolution_type = request.form.get('type', 'full')
    notes = request.form.get('notes', '').strip()

    conn = sqlite3.connect('locatia.db')
    c = conn.cursor()
    c.execute('SELECT is_resolved, user_id, type FROM items WHERE id = ?', (item_id,))
    row = c.fetchone()

    if not row:
        session['_flashes'] = ["Item not found."]
    elif row[0] == 1:
        session['_flashes'] = ["This item is already resolved."]
    else:
        item_user_id = row[1]
        item_type = row[2]

        # Update item resolution
        c.execute('''
                  UPDATE items
                  SET is_resolved       = 1,
                      resolution_status = ?,
                      description       = ?
                  WHERE id = ?
                  ''', (resolution_type, f"{notes} [RESOLVED]" if notes else "[RESOLVED]", item_id))

        # Award guardian points ONLY when item is resolved
        points_awarded = 10 if resolution_type == "full" else 5
        if item_type == "lost":
            # Owner gets points for reporting lost item that got resolved
            c.execute('''
                      UPDATE users
                      SET guardian_points = guardian_points + ?
                      WHERE id = ?
                      ''', (points_awarded, item_user_id))

        conn.commit()

        # Get points for notification
        c.execute('SELECT guardian_points FROM users WHERE id = ?', (item_user_id,))
        new_points = c.fetchone()[0]

        session['_flashes'] = [
            f"✅ Item marked as {resolution_type} resolved! {points_awarded} Guardian Points added to your account. Total: {new_points} points."]

    conn.close()
    return redirect('/dashboard')


@app.route('/rewards')
def rewards():
    if 'user_id' not in session:
        return redirect('/login')

    conn = sqlite3.connect('locatia.db')
    c = conn.cursor()
    c.execute('SELECT guardian_points FROM users WHERE id = ?', (session['user_id'],))
    points = c.fetchone()[0]
    conn.close()

    # Updated REWARDS (much harder to earn)
    rewards = [
        {"name": "Free Chai", "points": 100, "location": "Campus Canteen", "icon": "☕"},
        {"name": "10 Free Prints", "points": 150, "location": "Library", "icon": "🖨️"},
        {"name": "Exam Hall Priority Pass", "points": 300, "location": "Admin Office", "icon": "🎫"},
        {"name": "Free Photocopy (5 pages)", "points": 50, "location": "Stationery Shop", "icon": "📚"},
        {"name": "Campus Bus Pass (1 day)", "points": 250, "location": "Transport Office", "icon": "🚌"}
    ]

    content = f'''
    <div class="text-center mb-4">
        <h1 class="text-primary">🏆 Guardian Points</h1>
        <div class="display-1 fw-bold text-warning">{points}</div>
        <p class="lead">Redeem points for campus perks!</p>
    </div>

    <div class="row g-4 justify-content-center">
    '''
    for r in rewards:
        disabled = 'disabled' if points < r['points'] else ''
        content += f'''
        <div class="col-md-3">
            <div class="card h-100 shadow-sm">
                <div class="card-body text-center">
                    <div class="fs-1 mb-2">{r['icon']}</div>
                    <h4 class="card-title">{r['name']}</h4>
                    <p class="text-primary fw-bold fs-3">{r['points']} pts</p>
                    <p class="text-muted small">{r['location']}</p>
                    <button class="btn btn-primary w-100 {disabled}" onclick="alert('Redemption coming soon! Contact campus admin to claim.')">
                        {f"Redeem" if not disabled else "Not enough points"}
                    </button>
                </div>
            </div>
        </div>
        '''
    content += '''
    </div>

    <div class="alert alert-info mt-4">
        <h5>💡 How to Earn Points:</h5>
        <ul>
            <li>✅ Report a found item: <strong>No points yet</strong> (must be resolved first)</li>
            <li>🔍 Your lost item gets resolved: +10 points (full) / +5 points (partial)</li>
            <li>⭐ High emotional value resolution: Bonus visibility on Leaderboard</li>
        </ul>
        <p class="mb-0"><small>* Points are only awarded when items are successfully resolved. This ensures genuine community participation.</small></p>
    </div>
    '''
    return render_page(content, active_page='rewards')


@app.route('/leaderboard')
def leaderboard():
    conn = sqlite3.connect('locatia.db')
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    c.execute('''
              SELECT id, first_name, last_name, guardian_points, is_ambassador
              FROM users
              ORDER BY guardian_points DESC LIMIT 10
              ''')
    leaders = c.fetchall()
    conn.close()

    if not leaders:
        leaderboard_html = '''
        <div class="empty-state">
            <i class="bi bi-trophy fs-1 text-muted"></i>
            <p class="mt-2">No Guardians yet. Be the first to earn points!</p>
        </div>
        '''
    else:
        rows = []
        for rank, user in enumerate(leaders, 1):
            full_name = f"{user['first_name']} {user['last_name']}"
            points = user['guardian_points']
            ambassador_badge = '<span class="ambassador-badge">🌟 Ambassador</span>' if user['is_ambassador'] else ''
            medal = ""
            if rank == 1:
                medal = '<span class="text-warning">🥇</span>'
            elif rank == 2:
                medal = '<span class="text-secondary">🥈</span>'
            elif rank == 3:
                medal = '<span class="text-orange">🥉</span>'

            rows.append(f'''
            <tr>
                <td class="fw-bold">{rank}. {medal} {full_name} {ambassador_badge}</td>
                <td class="text-end"><span class="badge bg-primary fs-5">{points}</span></td>
            </tr>
            ''')
        leaderboard_html = f'''
        <div class="table-responsive">
            <table class="table table-hover align-middle">
                <thead class="table-light">
                    <tr>
                        <th>Guardian</th>
                        <th class="text-end">Points</th>
                    </tr>
                </thead>
                <tbody>
                    {"".join(rows)}
                </tbody>
            </table>
        </div>
        '''

    content = f'''
    <div class="text-center mb-4">
        <h1 class="text-primary">🏆 Campus Guardians</h1>
        <p class="lead text-muted">The community rankings</p>
    </div>

    {leaderboard_html}

    <div class="alert alert-light mt-4">
        <p><strong>How to climb the leaderboard:</strong></p>
        <ul>
            <li>✅ Report lost items that get resolved</li>
            <li>🤝 Help resolve others' items (coming soon)</li>
            <li>⭐ High emotional value items give bonus visibility</li>
        </ul>
        <p class="mb-0">* Top 3 Guardians get featured on campus digital boards!</p>
    </div>
    '''
    return render_page(content, active_page='leaderboard')


@app.route('/community')
def community():
    conn = sqlite3.connect('locatia.db')
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    c.execute('''
              SELECT id, first_name, last_name, campus_id, guardian_points, is_ambassador
              FROM users
              ORDER BY last_name, first_name
              ''')
    users = c.fetchall()
    conn.close()

    if not users:
        community_html = '''
        <div class="empty-state">
            <i class="bi bi-people fs-1 text-muted"></i>
            <p class="mt-2">No community members yet. Be the first to join!</p>
        </div>
        '''
    else:
        rows = []
        for user in users:
            full_name = f"{user['first_name']} {user['last_name']}"
            ambassador_badge = '<span class="ambassador-badge">🌟</span>' if user['is_ambassador'] else ''
            rows.append(f'''
            <tr>
                <td>{full_name} {ambassador_badge}</td>
                <td class="fw-monospace">{user['campus_id']}</td>
                <td><a href="/profile/{user['id']}" class="btn btn-sm btn-outline-primary">See Profile</a></td>
            </tr>
            ''')
        community_html = f'''
        <div class="table-responsive">
            <table class="table table-hover align-middle">
                <thead class="table-light">
                    <tr>
                        <th>Name</th>
                        <th>Campus ID</th>
                        <th>Profile</th>
                    </tr>
                </thead>
                <tbody>
                    {"".join(rows)}
                </tbody>
            </table>
        </div>
        '''

    content = f'''
    <div class="text-center mb-4">
        <h1 class="text-primary">👥 Campus Community</h1>
        <p class="lead text-muted">Connect with fellow Guardians</p>
    </div>

    {community_html}
    '''
    return render_page(content, active_page='community')


@app.route('/profile/<int:user_id>')
def profile(user_id):
    conn = sqlite3.connect('locatia.db')
    conn.row_factory = sqlite3.Row
    c = conn.cursor()

    # Get user details
    c.execute('''
              SELECT first_name, last_name, campus_id, guardian_points, is_ambassador
              FROM users
              WHERE id = ?
              ''', (user_id,))
    user = c.fetchone()

    if not user:
        session['_flashes'] = ["User not found."]
        return redirect('/community')

    # Get user stats
    c.execute('SELECT COUNT(*) FROM items WHERE user_id = ?', (user_id,))
    total_items = c.fetchone()[0]

    c.execute('SELECT COUNT(*) FROM items WHERE user_id = ? AND is_resolved = 1', (user_id,))
    resolved_items = c.fetchone()[0]

    c.execute('SELECT COUNT(*) FROM items WHERE user_id = ? AND type = "lost"', (user_id,))
    lost_items = c.fetchone()[0]

    c.execute('SELECT COUNT(*) FROM items WHERE user_id = ? AND type = "found"', (user_id,))
    found_items = c.fetchone()[0]

    conn.close()

    # Achievements calculation
    achievements = []
    if resolved_items >= 5:
        achievements.append("✅ 5 Items Resolved")
    if found_items >= 3:
        achievements.append("🤝 3 Good Samaritan Acts")
    if user['guardian_points'] >= 100:
        achievements.append("🏆 100+ Guardian Points")
    if user['is_ambassador']:
        achievements.append("🌟 Campus Ambassador")

    achievements_html = ''.join([f'<li class="list-group-item">{ach}</li>' for ach in
                                 achievements]) or '<li class="list-group-item text-muted">No achievements yet</li>'

    full_name = f"{user['first_name']} {user['last_name']}"
    ambassador_badge = '<span class="ambassador-badge">🌟 Campus Ambassador</span>' if user['is_ambassador'] else ''

    content = f'''
    <div class="row">
        <div class="col-md-4">
            <div class="card text-center mb-4">
                <div class="card-body">
                    <div class="logo-placeholder mx-auto mb-3" style="width:80px; height:80px; font-size:2rem;">
                        {full_name[0]}
                    </div>
                    <h3>{full_name} {ambassador_badge}</h3>
                    <p class="text-muted mb-1">Campus ID: {user['campus_id']}</p>
                    <div class="mt-3">
                        <span class="badge bg-primary fs-5 px-3 py-2">{user['guardian_points']} Points</span>
                    </div>
                </div>
            </div>

            <div class="card">
                <div class="card-header bg-light">
                    <h5 class="mb-0">Achievements</h5>
                </div>
                <ul class="list-group list-group-flush">
                    {achievements_html}
                </ul>
            </div>
        </div>

        <div class="col-md-8">
            <div class="card mb-4">
                <div class="card-header bg-light">
                    <h5 class="mb-0">Activity Stats</h5>
                </div>
                <div class="card-body">
                    <div class="row text-center">
                        <div class="col-6 col-md-3 mb-3">
                            <div class="display-6 fw-bold text-primary">{total_items}</div>
                            <small>Total Items</small>
                        </div>
                        <div class="col-6 col-md-3 mb-3">
                            <div class="display-6 fw-bold text-success">{resolved_items}</div>
                            <small>Resolved</small>
                        </div>
                        <div class="col-6 col-md-3 mb-3">
                            <div class="display-6 fw-bold text-danger">{lost_items}</div>
                            <small>Lost Items</small>
                        </div>
                        <div class="col-6 col-md-3 mb-3">
                            <div class="display-6 fw-bold text-success">{found_items}</div>
                            <small>Found Items</small>
                        </div>
                    </div>
                </div>
            </div>

            <div class="card">
                <div class="card-header bg-light">
                    <h5 class="mb-0">Recent Activity</h5>
                </div>
                <div class="card-body">
                    <div class="empty-state">
                        <i class="bi bi-clock-history fs-1 text-muted"></i>
                        <p class="mt-2">No recent activity to show</p>
                    </div>
                </div>
            </div>
        </div>
    </div>
    '''
    return render_page(content)


@app.route('/alerts')
def alerts():
    conn = sqlite3.connect('locatia.db')
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    c.execute('''
              SELECT id, message, category, created_at
              FROM alerts
              ORDER BY created_at DESC LIMIT 20
              ''')
    alert_records = c.fetchall()
    conn.close()

    alert_items = []
    for alert in alert_records:
        created_time = datetime.datetime.strptime(alert['created_at'], '%Y-%m-%d %H:%M:%S')
        time_str = time_ago(created_time)
        if time_str is None:  # Skip alerts older than 5 days
            continue

        icon = "🔔"
        bg_class = "alert-info"
        if alert['category'] == 'chai':
            icon = "☕"
            bg_class = "alert-warning"
        elif alert['category'] == 'monsoon':
            icon = "💧"
            bg_class = "alert-info"

        alert_items.append(f'''
        <div class="alert {bg_class} alert-item d-flex align-items-start">
            <div class="flex-shrink-0 me-2 fs-4">{icon}</div>
            <div>
                <div class="fw-bold">{alert['message']}</div>
                <small class="text-muted">{time_str}</small>
            </div>
        </div>
        ''')

    if not alert_items:
        alerts_html = '''
        <div class="empty-state">
            <i class="bi bi-bell fs-1 text-muted"></i>
            <p class="mt-2">No recent alerts</p>
            <p class="text-muted">Check back later for campus updates</p>
        </div>
        '''
    else:
        alerts_html = ''.join(alert_items)

    content = f'''
    <div class="text-center mb-4">
        <h1 class="text-primary">🔔 Campus Alerts</h1>
        <p class="lead text-muted">Real-time updates from the community</p>
    </div>

    {alerts_html}

    <div class="alert alert-light mt-4">
        <h5>🔔 How Alerts Work:</h5>
        <ul>
            <li>☕ <strong>Chai Break Alerts</strong>: Posted during peak chai times (11am & 4pm)</li>
            <li>💧 <strong>Monsoon Alerts</strong>: During rainy season (June-Sept) for water-damaged items</li>
            <li>⚠️ <strong>System Alerts</strong>: Important updates from campus admins</li>
        </ul>
        <p class="mb-0"><small>* Alerts auto-expire after 5 days to keep the feed fresh.</small></p>
    </div>
    '''
    return render_page(content, active_page='alerts')


@app.route('/stats')
def public_stats():
    conn = sqlite3.connect('locatia.db')
    c = conn.cursor()

    # Core stats
    c.execute('SELECT COUNT(*) FROM items WHERE type = "lost"')
    total_lost = c.fetchone()[0]
    c.execute('SELECT COUNT(*) FROM items WHERE type = "found"')
    total_found = c.fetchone()[0]
    c.execute('SELECT COUNT(*) FROM items WHERE is_resolved = 1')
    resolved = c.fetchone()[0]
    c.execute('SELECT COUNT(*) FROM items WHERE emotional_value > 7')
    high_value_items = c.fetchone()[0]

    # Guardian points stats
    c.execute('SELECT COUNT(*) FROM users')
    total_users = c.fetchone()[0]
    c.execute('SELECT SUM(guardian_points) FROM users')
    total_points = c.fetchone()[0] or 0
    c.execute('SELECT AVG(guardian_points) FROM users')
    avg_points = c.fetchone()[0] or 0

    conn.close()
    total = total_lost + total_found
    rate = round(resolved / total * 100, 1) if total > 0 else 0

    content = f'''
    <div class="text-center mb-4">
        <h2>📊 Campus Recovery Stats</h2>
        <p class="text-muted">Real impact on our campus community</p>
    </div>

    <div class="row text-center g-4 mb-4">
        <div class="col-md-3">
            <div class="card text-bg-danger">
                <div class="card-body">
                    <h3>{total_lost}</h3>
                    <p>Lost Items</p>
                </div>
            </div>
        </div>
        <div class="col-md-3">
            <div class="card text-bg-success">
                <div class="card-body">
                    <h3>{total_found}</h3>
                    <p>Found Items</p>
                </div>
            </div>
        </div>
        <div class="col-md-3">
            <div class="card text-bg-primary">
                <div class="card-body">
                    <h3>{rate}%</h3>
                    <p>Resolution Rate</p>
                </div>
            </div>
        </div>
        <div class="col-md-3">
            <div class="card text-bg-warning text-dark">
                <div class="card-body">
                    <h3>{high_value_items}</h3>
                    <p>High-Value Items</p>
                </div>
            </div>
        </div>
    </div>

    <!-- Charts Section -->
    <div class="row mb-4">
        <div class="col-md-6">
            <div class="card">
                <div class="card-header bg-primary text-white">
                    <h5 class="mb-0">Item Types Distribution</h5>
                </div>
                <div class="card-body">
                    <canvas id="itemTypeChart" width="400" height="300"></canvas>
                </div>
            </div>
        </div>
        <div class="col-md-6">
            <div class="card">
                <div class="card-header bg-success text-white">
                    <h5 class="mb-0">Resolution Status</h5>
                </div>
                <div class="card-body">
                    <canvas id="resolutionChart" width="400" height="300"></canvas>
                </div>
            </div>
        </div>
    </div>

    <div class="card mb-4">
        <div class="card-header bg-primary text-white">
            <h5 class="mb-0">🏆 Guardian Community</h5>
        </div>
        <div class="card-body">
            <p>Total Guardians: <strong>{total_users}</strong></p>
            <p>Average Points per Guardian: <strong>{avg_points:.1f}</strong></p>
            <p>Total Points in Ecosystem: <strong>{total_points:,}</strong></p>

            <div class="progress mb-3" style="height: 20px;">
                <div class="progress-bar bg-warning" role="progressbar" style="width: 35%;" aria-valuenow="35" aria-valuemin="0" aria-valuemax="100">
                    35% have over 50 points
                </div>
            </div>
            <p class="text-muted">Campus partners: Canteen, Library, Stationery Shop, Transport Office</p>
        </div>
    </div>

    <div class="text-center">
        <a href="{'/' if 'user_id' not in session else '/dashboard'}" class="btn btn-outline-primary">← Back</a>
    </div>

    <script>
        // Item Types Pie Chart
        const ctx1 = document.getElementById('itemTypeChart').getContext('2d');
        new Chart(ctx1, {{
            type: 'pie',
            data: {{
                labels: ['Lost Items', 'Found Items'],
                datasets: [{{
                    data: [{total_lost}, {total_found}],
                    backgroundColor: ['#dc2626', '#059669'],
                    borderWidth: 0
                }}]
            }},
            options: {{
                responsive: true,
                maintainAspectRatio: false,
                plugins: {{
                    legend: {{
                        position: 'bottom',
                    }}
                }}
            }}
        }});

        // Resolution Status Bar Chart
        const ctx2 = document.getElementById('resolutionChart').getContext('2d');
        new Chart(ctx2, {{
            type: 'bar',
            data: {{
                labels: ['Resolved', 'Active'],
                datasets: [{{
                    label: 'Items Count',
                    data: [{resolved}, {total - resolved}],
                    backgroundColor: ['#2563eb', '#64748b'],
                    borderRadius: 6,
                    borderSkipped: false
                }}]
            }},
            options: {{
                responsive: true,
                maintainAspectRatio: false,
                plugins: {{
                    legend: {{
                        display: false
                    }}
                }},
                scales: {{
                    y: {{
                        beginAtZero: true,
                        grid: {{
                            color: 'rgba(0, 0, 0, 0.05)'
                        }}
                    }},
                    x: {{
                        grid: {{
                            display: false
                        }}
                    }}
                }}
            }}
        }});
    </script>
    '''
    return render_page(content, active_page='stats')


@app.route('/logout')
def logout():
    session.clear()
    session['_flashes'] = ["You have been logged out."]
    return redirect('/')


@app.route('/static/<path:filename>')
def static_files(filename):
    return send_from_directory('static', filename)


if __name__ == '__main__':
    app.run(debug=True, host='0.0.0.0', port=5000)
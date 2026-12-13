from __future__ import annotations

from html import escape


def demo_application_html(pathname: str = "/demo") -> str:
    if "/calendar" in pathname:
        title, heading, subtitle = "Leave Calendar", "Leave Calendar", "Review planned leave by date."
    elif "/requests" in pathname:
        title, heading, subtitle = "Leave Requests", "Leave Requests", "Browse leave requests and their current status."
    elif "/details" in pathname:
        title, heading, subtitle = "Leave Details", "Leave Request Details", "Read-only example record detail."
    else:
        title, heading, subtitle = "Leave Management", "Leave Management", "Review leave requests, statuses and upcoming leave."
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{escape(title)} | QA Demo</title>
<style>body{{font:15px system-ui;margin:32px auto;max-width:1000px;padding:0 24px;color:#192838}}.toolbar{{display:flex;gap:8px;margin:20px 0}}input,button{{padding:10px;border:1px solid #ccd5de;border-radius:6px}}table{{width:100%;border-collapse:collapse}}td,th{{padding:12px;border-bottom:1px solid #ddd;text-align:left}}a{{margin-right:16px}}</style></head>
<body><p>AYKSA / QA Sandbox · READ-ONLY DEMO</p><h1>{escape(heading)}</h1><p>{escape(subtitle)}</p>
<div class="toolbar"><input type="search" aria-label="Search leave requests" placeholder="Search leave requests">
<button type="button" aria-label="Filter pending">Pending</button><button type="button" aria-label="Filter approved">Approved</button></div>
<table><thead><tr><th>Employee</th><th>Leave type</th><th>Status</th></tr></thead><tbody>
<tr><td>Arun Kumar</td><td>Casual Leave</td><td>Pending</td></tr><tr><td>Priya S</td><td>Annual Leave</td><td>Approved</td></tr>
<tr><td>Rahul M</td><td>Sick Leave</td><td>Pending</td></tr></tbody></table>
<p><a href="/demo/leave/requests">View requests</a><a href="/demo/leave/calendar">Open calendar</a><a href="/demo/leave/details/1001">View a request</a></p>
<p>This synthetic demo is read-only. Search and filters do not modify records.</p></body></html>"""

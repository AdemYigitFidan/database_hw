"""Server-side inline SVG charts and OLS linear-regression forecasts for /admin/analytics.

Pure Python + HTML5 inline <svg>: zero JavaScript, zero external CDN links, <5 ms per page.
Every chart is computed live from the SQL result rows returned by db/queries.sql."""
from collections import Counter
from datetime import timedelta
from html import escape

from markupsafe import Markup

INK = "#0f172a"        # actual data (black / slate-900)
UP_BLUE = "#2563eb"    # rising forecast / highlight (blue-600)
DOWN_RED = "#dc2626"   # falling forecast / warning (red-600)
MUTED = "#64748b"      # axis labels (slate-500)
GRID = "#e2e8f0"       # subtle gridlines (slate-200)
TRACK = "#f1f5f9"      # bar track (slate-100)
ACCENT = "#0d9488"     # secondary teal accent


def _ols(values):
    """Ordinary least squares linear regression y = a + b*x for x = 0..n-1.
    Returns (intercept, slope)."""
    n = len(values)
    if n < 2:
        return (float(values[0]) if values else 0.0), 0.0
    xs = range(n)
    mx = (n - 1) / 2.0
    my = sum(values) / n
    denom = sum((x - mx) ** 2 for x in xs)
    if denom == 0:
        return my, 0.0
    slope = sum((x - mx) * (y - my) for x, y in zip(xs, values)) / denom
    intercept = my - slope * mx
    return intercept, slope


def _fmt_date(d):
    if hasattr(d, "strftime"):
        return d.strftime("%d %b")
    return str(d)[-5:]


def _short(text, limit=20):
    s = str(text)
    return s if len(s) <= limit else s[: limit - 1] + "…"


def _line_forecast_svg(labels, actuals, forecast_labels, forecast_vals, rising=True,
                       fit_line=None, avg_val=None, unit="", title=""):
    """Clean time-series line chart: solid black actuals + dashed blue/red OLS forecast."""
    n_act = len(actuals)
    n_for = len(forecast_vals)
    total_pts = n_act + n_for
    if n_act == 0:
        return ""

    W, H = 740, 220
    ML, MR, MT, MB = 46, 24, 28, 34
    PW, PH = W - ML - MR, H - MT - MB

    all_y = list(actuals) + list(forecast_vals) + ([avg_val] if avg_val is not None else [])
    if fit_line:
        all_y.extend(fit_line)
    y_min = min(0.0, min(all_y))
    y_max = max(all_y) if all_y else 1.0
    if y_max <= y_min:
        y_max = y_min + 1.0
    y_pad = (y_max - y_min) * 0.14
    y_top = y_max + y_pad
    y_bot = max(0.0, y_min)

    def px(i):
        return ML + (PW * i / max(1, total_pts - 1))

    def py(v):
        return MT + PH - (PH * (v - y_bot) / max(1e-9, y_top - y_bot))

    f_color = UP_BLUE if rising else DOWN_RED
    f_bg = "rgba(37,99,235,0.08)" if rising else "rgba(220,38,38,0.08)"

    parts = [f'<svg class="analytics-svg" viewBox="0 0 {W} {H}" role="img" aria-label="{escape(title)}">']

    # Horizontal gridlines (4 ticks)
    for k in range(5):
        v = y_bot + (y_top - y_bot) * k / 4
        y = py(v)
        parts.append(f'<line x1="{ML}" y1="{y:.1f}" x2="{W - MR}" y2="{y:.1f}" stroke="{GRID}" stroke-width="1"/>')
        lbl = f"{v:.0f}{unit}"
        parts.append(f'<text x="{ML - 8}" y="{y + 3.5:.1f}" text-anchor="end" fill="{MUTED}" font-size="10" class="svg-mono">{escape(lbl)}</text>')

    # Shaded forecast zone
    if n_for > 0:
        split_x = px(n_act - 1)
        end_x = px(total_pts - 1)
        parts.append(f'<rect x="{split_x:.1f}" y="{MT}" width="{max(0, end_x - split_x):.1f}" height="{PH}" fill="{f_bg}"/>')
        parts.append(f'<line x1="{split_x:.1f}" y1="{MT}" x2="{split_x:.1f}" y2="{MT + PH}" stroke="{MUTED}" stroke-width="1" stroke-dasharray="3 3"/>')
        parts.append(f'<text x="{split_x + 6:.1f}" y="{MT + 12}" fill="{f_color}" font-size="10" font-weight="600">OLS Forecast</text>')

    # Overall average reference line (label placed cleanly on a white chip)
    if avg_val is not None:
        ay = py(avg_val)
        parts.append(f'<line x1="{ML}" y1="{ay:.1f}" x2="{W - MR}" y2="{ay:.1f}" stroke="{MUTED}" stroke-width="1" stroke-dasharray="4 4"/>')
        parts.append(f'<rect x="{ML + 3}" y="{ay - 13:.1f}" width="52" height="12" rx="2" fill="rgba(255,255,255,0.88)"/>')
        parts.append(f'<text x="{ML + 6}" y="{ay - 4:.1f}" fill="{MUTED}" font-size="9.5" class="svg-mono">avg {avg_val:.1f}{unit}</text>')

    # Faint historical OLS trendline showing why the projection starts where it does
    if fit_line and len(fit_line) == 2:
        parts.append(
            f'<line x1="{px(0):.1f}" y1="{py(fit_line[0]):.1f}" '
            f'x2="{px(n_act - 1):.1f}" y2="{py(fit_line[1]):.1f}" '
            f'stroke="{f_color}" stroke-opacity="0.4" stroke-width="1.4" stroke-dasharray="2 3"/>'
        )

    # Actual area fill + solid black line
    act_pts = [(px(i), py(v)) for i, v in enumerate(actuals)]
    poly_pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in act_pts)
    area_pts = f"{act_pts[0][0]:.1f},{MT + PH:.1f} {poly_pts} {act_pts[-1][0]:.1f},{MT + PH:.1f}"
    parts.append(f'<polygon points="{area_pts}" fill="rgba(15,23,42,0.06)"/>')
    parts.append(f'<polyline points="{poly_pts}" fill="none" stroke="{INK}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round"/>')
    for (x, y), lbl, v in zip(act_pts, labels, actuals):
        parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="2.7" fill="{INK}"><title>{escape(lbl)}: {v:.1f}{unit}</title></circle>')

    # Forecast dashed line (continues smoothly from the OLS fit endpoint at x = n_act - 1)
    if n_for > 0:
        start_pt = (px(n_act - 1), py(fit_line[1])) if (fit_line and len(fit_line) == 2) else act_pts[-1]
        for_pts = [start_pt] + [(px(n_act + j), py(v)) for j, v in enumerate(forecast_vals)]
        f_poly = " ".join(f"{x:.1f},{y:.1f}" for x, y in for_pts)
        parts.append(f'<polyline points="{f_poly}" fill="none" stroke="{f_color}" stroke-width="2.3" stroke-dasharray="6 4" stroke-linejoin="round" stroke-linecap="round"/>')
        for (x, y), lbl, v in zip(for_pts[1:], forecast_labels, forecast_vals):
            parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.2" fill="#ffffff" stroke="{f_color}" stroke-width="2"><title>{escape(lbl)} (forecast): {v:.1f}{unit}</title></circle>')
        lx, ly = for_pts[-1]
        parts.append(f'<text x="{lx:.1f}" y="{max(MT + 11, ly - 8):.1f}" text-anchor="end" fill="{f_color}" font-size="10.5" font-weight="700" class="svg-mono">{forecast_vals[-1]:.1f}{unit}</text>')

    # X-axis labels (evenly spaced, ~6 ticks)
    all_labels = list(labels) + list(forecast_labels)
    step = max(1, (total_pts - 1) // 6)
    shown_idx = list(range(0, total_pts, step))
    if (total_pts - 1) not in shown_idx:
        if total_pts - 1 - shown_idx[-1] < max(1, step // 2):
            shown_idx[-1] = total_pts - 1
        else:
            shown_idx.append(total_pts - 1)
    for i in shown_idx:
        x = px(i)
        color = f_color if i >= n_act else MUTED
        parts.append(f'<text x="{x:.1f}" y="{H - 10}" text-anchor="middle" fill="{color}" font-size="10" class="svg-mono">{escape(all_labels[i])}</text>')

    parts.append("</svg>")
    return Markup("".join(parts))


def _hbar_svg(items, max_val=None, avg_val=None, unit="", title="", secondary_label=False):
    """Clean horizontal bar chart. items = [(label, val, sub_val_or_None, color, right_text)]."""
    if not items:
        return ""
    row_h = 28
    W = 740
    ML, MR, MT, MB = 152, 92, 22, 16
    H = MT + MB + len(items) * row_h
    PW = W - ML - MR
    hi = float(max_val if max_val is not None else max((it[1] for it in items), default=1) or 1)

    parts = [f'<svg class="analytics-svg" viewBox="0 0 {W} {H}" role="img" aria-label="{escape(title)}">']

    if avg_val is not None and hi > 0:
        ax = ML + PW * min(1.0, avg_val / hi)
        parts.append(f'<line x1="{ax:.1f}" y1="{MT - 6}" x2="{ax:.1f}" y2="{H - MB}" stroke="{MUTED}" stroke-width="1" stroke-dasharray="4 3"/>')
        parts.append(f'<text x="{ax:.1f}" y="{MT - 9}" text-anchor="middle" fill="{MUTED}" font-size="9.5" class="svg-mono">avg {avg_val:.1f}{unit}</text>')

    for idx, (label, val, sub_val, color, right_text) in enumerate(items):
        y = MT + idx * row_h
        bar_y = y + 6
        bar_h = 14
        w = max(2.0, PW * (float(val) / hi)) if val > 0 else 0.0
        parts.append(f'<text x="{ML - 10}" y="{y + 17}" text-anchor="end" fill="{INK}" font-size="11">{escape(_short(label, 21))}</text>')
        parts.append(f'<rect x="{ML}" y="{bar_y}" width="{PW}" height="{bar_h}" rx="3" fill="{TRACK}"/>')
        if w > 0:
            parts.append(f'<rect x="{ML}" y="{bar_y}" width="{w:.1f}" height="{bar_h}" rx="3" fill="{color}"/>')
        if sub_val is not None and sub_val > 0 and hi > 0:
            sw = max(2.0, PW * (float(sub_val) / hi))
            parts.append(f'<rect x="{ML}" y="{bar_y}" width="{min(sw, w):.1f}" height="{bar_h}" rx="3" fill="{UP_BLUE}"/>')
        parts.append(f'<text x="{ML + PW + 8}" y="{y + 17}" fill="{INK}" font-size="10.5" class="svg-mono">{escape(right_text)}</text>')

    parts.append("</svg>")
    return Markup("".join(parts))


def _proportion_svg(segments, title=""):
    """Single clean 100% stacked proportion bar. segments = [(label, count, color)]."""
    total = sum(c for _, c, _ in segments)
    if total <= 0:
        return ""
    W, H = 740, 68
    ML, MR = 12, 12
    PW = W - ML - MR
    parts = [f'<svg class="analytics-svg" viewBox="0 0 {W} {H}" role="img" aria-label="{escape(title)}">']
    x = float(ML)
    for label, count, color in segments:
        if count <= 0:
            continue
        w = PW * count / total
        pct = 100.0 * count / total
        parts.append(f'<rect x="{x:.1f}" y="12" width="{w:.1f}" height="24" rx="4" fill="{color}"/>')
        if w > 85:
            parts.append(f'<text x="{x + w / 2:.1f}" y="28" text-anchor="middle" fill="#ffffff" font-size="11" font-weight="600">{escape(label)} · {count} ({pct:.0f}%)</text>')
        x += w
    lx = float(ML)
    for label, count, color in segments:
        pct = 100.0 * count / total
        parts.append(f'<rect x="{lx:.1f}" y="48" width="10" height="10" rx="2" fill="{color}"/>')
        txt = f"{label}: {count} ({pct:.0f}%)"
        parts.append(f'<text x="{lx + 15:.1f}" y="57" fill="{INK}" font-size="11" class="svg-mono">{escape(txt)}</text>')
        lx += max(150, len(txt) * 7.5 + 28)
    parts.append("</svg>")
    return Markup("".join(parts))


def build_visual(key, rows):
    """Build {'summary', 'kpis', 'svg', 'legend', 'note'} for a query result."""
    if not rows:
        return None

    if key == "daily_running_total":
        ordered = list(reversed(rows))  # oldest -> newest
        labels = [_fmt_date(r["gun"]) for r in ordered]
        vals = [float(r["gunluk_ders"]) for r in ordered]
        intercept, slope = _ols(vals)
        last_date = ordered[-1]["gun"]
        steps = 5
        f_dates = []
        d = last_date
        while len(f_dates) < steps:
            d = d + timedelta(days=1)
            if d.weekday() != 6:  # skip Sundays (no lessons on Sundays)
                f_dates.append(d)
        f_labels = [_fmt_date(x) for x in f_dates]
        f_vals = [max(0.0, intercept + slope * (len(vals) + i)) for i in range(steps)]
        avg_all = float(ordered[-1]["tum_gunlerin_ortalamasi"])
        rising = slope >= 0
        trend_word = "Rising" if rising else "Falling"
        trend_tone = "up" if rising else "down"
        fit_line = (max(0.0, intercept), max(0.0, intercept + slope * (len(vals) - 1)))
        return {
            "summary": f"Avg {avg_all:.0f}/day · 5-day OLS: {trend_word.lower()} ({slope:+.2f}/day → {f_vals[-1]:.1f})",
            "trend_tone": trend_tone,
            "kpis": [
                ("Latest day", f"{int(vals[-1])} lessons", None),
                ("Overall avg", f"{avg_all:.0f} / day", None),
                ("OLS slope", f"{slope:+.2f} / day", trend_tone),
                ("5-day projection", f"{f_vals[-1]:.1f} lessons", trend_tone),
            ],
            "svg": _line_forecast_svg(labels, vals, f_labels, f_vals, rising=rising, fit_line=fit_line,
                                      avg_val=avg_all, title="Daily active lessons with 5-day OLS forecast"),
            "legend": [
                ("Actual daily lessons", INK, False),
                (f"5-day OLS forecast ({trend_word.lower()})", UP_BLUE if rising else DOWN_RED, True),
            ],
            "note": "Linear regression (OLS) fit on the last 30 active days; Sundays skipped.",
        }

    if key == "weekly_cancel_rate":
        ordered = list(reversed(rows))  # oldest -> newest
        labels = [_fmt_date(r["hafta_basi"]) for r in ordered]
        vals = [float(r["toplam_ders"]) for r in ordered]
        cancels = [float(r["iptal_yuzdesi"]) for r in ordered]
        intercept, slope = _ols(vals)
        last_monday = ordered[-1]["hafta_basi"]
        steps = 3
        f_labels = [_fmt_date(last_monday + timedelta(days=7 * (i + 1))) for i in range(steps)]
        f_vals = [max(0.0, intercept + slope * (len(vals) + i)) for i in range(steps)]
        avg_lessons = sum(vals) / len(vals)
        avg_cancel = sum(cancels) / len(cancels)
        rising = slope >= 0
        trend_word = "Rising" if rising else "Falling"
        trend_tone = "up" if rising else "down"
        fit_line = (max(0.0, intercept), max(0.0, intercept + slope * (len(vals) - 1)))
        return {
            "summary": f"Avg {avg_lessons:.0f}/wk · {avg_cancel:.1f}% cancel · 3-wk OLS: {trend_word.lower()} ({slope:+.2f}/wk → {f_vals[-1]:.1f})",
            "trend_tone": trend_tone,
            "kpis": [
                ("Avg weekly load", f"{avg_lessons:.1f} lessons", None),
                ("Avg cancel rate", f"{avg_cancel:.1f}%", None),
                ("OLS slope", f"{slope:+.2f} / week", trend_tone),
                ("3-week projection", f"{f_vals[-1]:.1f} lessons", trend_tone),
            ],
            "svg": _line_forecast_svg(labels, vals, f_labels, f_vals, rising=rising, fit_line=fit_line,
                                      avg_val=avg_lessons, title="Weekly lessons with 3-week OLS forecast"),
            "legend": [
                ("Actual weekly lessons", INK, False),
                (f"3-week OLS forecast ({trend_word.lower()})", UP_BLUE if rising else DOWN_RED, True),
            ],
            "note": "Linear regression (OLS) fit on the last 12 weeks; current week is still in progress.",
        }

    if key == "classroom_utilization":
        avg_u = sum(float(r["doluluk_yuzde"]) for r in rows) / len(rows)
        hi = max(rows, key=lambda r: r["doluluk_yuzde"])
        lo = min(rows, key=lambda r: r["doluluk_yuzde"])
        items = []
        for r in rows:
            u = float(r["doluluk_yuzde"])
            color = UP_BLUE if u > avg_u else (DOWN_RED if u == lo["doluluk_yuzde"] and u < avg_u else INK)
            items.append((f"{r['sinif']} (cap {r['kapasite']})", u, None, color, f"{int(u)}% ({r['dolu_slot']})"))
        return {
            "summary": f"Top {hi['sinif']} ({hi['doluluk_yuzde']}%) · Avg {avg_u:.1f}%",
            "kpis": [
                ("Busiest room", f"{hi['sinif']} ({hi['doluluk_yuzde']}%)", "up"),
                ("Least used", f"{lo['sinif']} ({lo['doluluk_yuzde']}%)", "down"),
                ("Average utilization", f"{avg_u:.1f}%", None),
                ("Total active slots", f"{sum(int(r['dolu_slot']) for r in rows)}", None),
            ],
            "svg": _hbar_svg(items, max_val=max(25.0, float(hi["doluluk_yuzde"]) * 1.25), avg_val=avg_u, unit="%", title="Classroom utilization percentage"),
            "legend": [("Above average", UP_BLUE, False), ("At/near average", INK, False), ("Lowest utilization", DOWN_RED, False)],
            "note": "Share of available (active days × 11 slots) filled per classroom.",
        }

    if key == "busy_teachers":
        avg_d = sum(float(r["ders_sayisi"]) for r in rows) / len(rows)
        avg_pub = sum(float(r["acik_ders_yuzdesi"]) for r in rows) / len(rows)
        top = rows[0]
        items = [
            (r["ogretmen"], float(r["ders_sayisi"]), float(r["acik_ders"]), INK,
             f"{r['ders_sayisi']} ({r['acik_ders_yuzdesi']}% pub)")
            for r in rows
        ]
        return {
            "summary": f"Top {top['ogretmen']} ({top['ders_sayisi']}) · {len(rows)} above avg",
            "kpis": [
                ("Top teacher", f"{top['ogretmen']} ({top['ders_sayisi']})", "up"),
                ("Group average", f"{avg_d:.1f} lessons", None),
                ("Avg public share", f"{avg_pub:.0f}%", "up"),
            ],
            "svg": _hbar_svg(items, avg_val=avg_d, title="Above-average teachers: total vs public lessons"),
            "legend": [("Private lessons (total bar)", INK, False), ("Public lessons portion", UP_BLUE, False)],
            "note": "Every teacher listed exceeds the school-wide average lesson count.",
        }

    if key == "teacher_rank":
        by_subject = {}
        for r in rows:
            by_subject[r["brans"]] = by_subject.get(r["brans"], 0) + int(r["ders_sayisi"])
        top_subjects = sorted(by_subject.items(), key=lambda x: (-x[1], x[0]))[:10]
        avg_s = sum(v for _, v in top_subjects) / len(top_subjects)
        items = [(subj, float(tot), None, UP_BLUE if tot >= avg_s else INK, f"{tot} lessons") for subj, tot in top_subjects]
        best_row = max(rows, key=lambda r: r["ders_sayisi"])
        return {
            "summary": f"{len(by_subject)} subjects · Top {best_row['ogretmen']} ({best_row['ders_sayisi']})",
            "kpis": [
                ("Subjects ranked", f"{len(by_subject)}", None),
                ("Top individual", f"{best_row['ogretmen']} ({best_row['ders_sayisi']})", "up"),
                ("Top subject (top-3 sum)", f"{top_subjects[0][0]} ({top_subjects[0][1]})", None),
            ],
            "svg": _hbar_svg(items, avg_val=avg_s, title="Lesson total across top-3 teachers by subject"),
            "legend": [("Above average subject volume", UP_BLUE, False), ("Below average", INK, False)],
            "note": "Combined active lessons of each subject's top-3 ranked teachers.",
        }

    if key == "popular_public_lessons":
        avg_fill = sum(float(r["doluluk_yuzde"]) for r in rows) / len(rows)
        shown = rows[:10]
        items = [
            (f"{_fmt_date(r['tarih'])} {r['brans']}", float(r["doluluk_yuzde"]), None,
             UP_BLUE if r["doluluk_yuzde"] >= 80 else ACCENT,
             f"{r['doluluk_yuzde']}% ({r['katilimci']}/{r['kapasite']})")
            for r in shown
        ]
        return {
            "summary": f"Max {rows[0]['doluluk_yuzde']}% full · Avg {avg_fill:.0f}%",
            "kpis": [
                ("Peak fill rate", f"{rows[0]['doluluk_yuzde']}%", "up"),
                ("Average fill rate", f"{avg_fill:.1f}%", None),
                ("Total seats filled", f"{sum(int(r['katilimci']) for r in rows)}", None),
            ],
            "svg": _hbar_svg(items, max_val=100.0, avg_val=avg_fill, unit="%", title="Most popular public lessons fill rate"),
            "legend": [("80%+ full", UP_BLUE, False), ("50%–79% full", ACCENT, False)],
            "note": "Showing top 10 of 15 public lessons with at least 50% classroom capacity filled.",
        }

    if key == "students_without_lessons":
        paid = sum(1 for r in rows if r["kayit_ucreti"] == "odendi")
        unpaid = len(rows) - paid
        return {
            "summary": f"{unpaid} unpaid · {paid} paid without lessons",
            "kpis": [
                ("Shown (limit 20)", f"{len(rows)} students", None),
                ("Unpaid fee", f"{unpaid}", "down" if unpaid else None),
                ("Paid but no lessons", f"{paid}", "up" if paid else None),
            ],
            "svg": _proportion_svg([("Unpaid (odenmedi)", unpaid, DOWN_RED), ("Paid (odendi)", paid, UP_BLUE)],
                                   title="Payment status of students without active lessons"),
            "legend": [],
            "note": "Breakdown of the 20 listed students with zero active lessons by registration fee status.",
        }

    if key == "first_lesson_per_student":
        counts = Counter(r["brans"] for r in rows)
        top_items = counts.most_common()
        items = [(subj, float(cnt), None, UP_BLUE if cnt == top_items[0][1] else INK, f"{cnt} students") for subj, cnt in top_items]
        earliest = min(r["ilk_ders_tarihi"] for r in rows)
        return {
            "summary": f"Most common start: {top_items[0][0]} ({top_items[0][1]}) · Earliest {_fmt_date(earliest)}",
            "kpis": [
                ("Sample size", f"{len(rows)} students", None),
                ("Starting subjects", f"{len(counts)}", None),
                ("Most common start", f"{top_items[0][0]} ({top_items[0][1]})", "up"),
            ],
            "svg": _hbar_svg(items, title="Starting subject distribution for first lessons"),
            "legend": [("Most frequent first subject", UP_BLUE, False), ("Other starting subjects", INK, False)],
            "note": "Distribution of the first active subject taken across the 15 earliest student enrollments.",
        }

    return None

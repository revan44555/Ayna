"""Ayna: Azərbaycanın açıq məlumat portallarının keyfiyyətini yoxlayır.

Portallar CKAN əsaslıdır, ona görə standart CKAN API (package_list, package_show)
istifadə olunur. Skript yalnız oxuyur və heç nəyi dəyişmir.

İstifadə:
    python monitor.py --portal all --out data
    python monitor.py --portal opendata.az --limit 20 --check-links
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import sys
import time
from pathlib import Path

import requests

USER_AGENT = "Ayna/0.1 (open data quality monitor; +https://github.com/revan44555/Ayna)"  # HTTP başlıqları yalnız ASCII/latin-1 ola bilər
TIMEOUT = 30
LINK_TIMEOUT = 10
STALE_DAYS = 365

# Hər portal üçün CKAN API-nin ola biləcəyi baza ünvanları (ilk işləyən seçilir).
# opendata.az-ın ön səhifəsi ayrı saytdır, CKAN arxa planı admin.opendata.az-dadır.
PORTALS = {
    "opendata.az": ["https://admin.opendata.az", "https://opendata.az"],
    "public-data": ["https://opendata.vxsida.gov.az"],  # CKAN olması təsdiqlənməyib
}
# "--portal all" yalnız təsdiqlənmiş portalları əhatə edir
DEFAULT_PORTALS = ["opendata.az"]
PAGE_SIZE = 500

CSV_FIELDS = [
    "portal",
    "id",
    "title",
    "modified",
    "age_days",
    "stale",
    "has_description",
    "has_license",
    "resource_count",
    "broken_resources",
    "issues",
    "error",
]


# ---------------------------------------------------------------------------
# CKAN API
# ---------------------------------------------------------------------------

def ckan_call(base_url: str, action: str, **params):
    """CKAN API-yə sorğu göndərir və "result" hissəsini qaytarır."""
    resp = requests.get(
        f"{base_url}/api/3/action/{action}",
        params=params,
        headers={"User-Agent": USER_AGENT},
        timeout=TIMEOUT,
    )
    if resp.status_code >= 400:
        snippet = " ".join(resp.text.split())[:150]
        server = resp.headers.get("server", "?")
        raise RuntimeError(f"HTTP {resp.status_code} (server={server}): {snippet}")
    payload = resp.json()
    if not payload.get("success"):
        raise RuntimeError(f"CKAN {action} xətası: {payload.get('error')}")
    return payload["result"]


def detect_base(candidates: list[str]) -> str:
    """CKAN API-yə cavab verən ilk baza ünvanını tapır."""
    errors = []
    for base in candidates:
        try:
            ckan_call(base, "package_list", limit=1)
            return base
        except Exception as exc:
            errors.append(f"{base}: {exc}")
    raise RuntimeError("CKAN API tapılmadı: " + " | ".join(errors))


def fetch_packages(base: str, limit=None, delay=1.0):
    """Bütün datasetləri qaytarır: (paketlər, [(id, xəta), ...]).

    Əvvəl package_search ilə səhifə-səhifə (az sorğu), alınmasa package_list + package_show.
    """
    try:
        packages, start = [], 0
        while True:
            rows = PAGE_SIZE if not limit else min(PAGE_SIZE, limit - len(packages))
            result = ckan_call(base, "package_search", rows=rows, start=start, sort="name asc")
            batch = result.get("results", [])
            packages.extend(batch)
            start += len(batch)
            if not batch or start >= result.get("count", 0) or (limit and len(packages) >= limit):
                return packages, []
            time.sleep(delay)
    except Exception as exc:
        print(f"package_search alınmadı ({exc!r}), package_list ilə davam edirəm", file=sys.stderr)

    packages, errors = [], []
    ids = ckan_call(base, "package_list")
    if limit:
        ids = ids[:limit]
    for pid in ids:
        try:
            packages.append(ckan_call(base, "package_show", id=pid))
        except Exception as exc:
            errors.append((pid, str(exc)[:200]))
        time.sleep(delay)
    return packages, errors


def link_ok(url: str) -> bool:
    """Linkin açılıb-açılmadığını yoxlayır. Əvvəl HEAD, sonra GET cəhd edilir."""
    for method in (requests.head, requests.get):
        try:
            resp = method(
                url,
                allow_redirects=True,
                timeout=LINK_TIMEOUT,
                stream=True,
                headers={"User-Agent": USER_AGENT},
            )
            resp.close()
            if resp.status_code < 400:
                return True
        except requests.RequestException:
            continue
    return False


# ---------------------------------------------------------------------------
# Analiz
# ---------------------------------------------------------------------------

def parse_modified(value):
    """CKAN tarix sətrini UTC naive datetime-a çevirir. Tanınmasa None qaytarır."""
    if not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(dt.timezone.utc).replace(tzinfo=None)
    return parsed


def analyze_package(pkg: dict, portal: str, now: dt.datetime, check_link=None) -> dict:
    """Bir datasetin keyfiyyət göstəricilərini hesablayır."""
    issues = []

    modified = parse_modified(pkg.get("metadata_modified"))
    age_days = (now - modified).days if modified else None
    stale = age_days is not None and age_days > STALE_DAYS
    if modified is None:
        issues.append("yenilənmə tarixi yoxdur")
    elif stale:
        issues.append(f"{STALE_DAYS} gündən köhnədir")

    has_description = bool((pkg.get("notes") or "").strip())
    if not has_description:
        issues.append("təsvir yoxdur")

    has_license = bool(pkg.get("license_id"))
    if not has_license:
        issues.append("lisenziya göstərilməyib")

    resources = pkg.get("resources") or []
    if not resources:
        issues.append("resurs (fayl/link) yoxdur")

    broken = 0
    if check_link is not None:
        for res in resources:
            url = res.get("url")
            if url and not check_link(url):
                broken += 1
        if broken:
            issues.append(f"{broken} qırıq link")

    return {
        "portal": portal,
        "id": pkg.get("name", ""),
        "title": pkg.get("title", ""),
        "modified": modified.date().isoformat() if modified else "",
        "age_days": age_days if age_days is not None else "",
        "stale": stale,
        "has_description": has_description,
        "has_license": has_license,
        "resource_count": len(resources),
        "broken_resources": broken if check_link is not None else "",
        "issues": "; ".join(issues),
        "error": "",
    }


def error_row(portal: str, pid: str, message: str) -> dict:
    """Dataset yoxlanılarkən xəta olarsa, onu hesabatda ayrıca qeyd edir."""
    row = {field: "" for field in CSV_FIELDS}
    row.update({"portal": portal, "id": pid, "error": message})
    return row


def collect(portal: str, limit=None, check_links=False, delay=1.0) -> list[dict]:
    """Portaldakı bütün (və ya limitli sayda) datasetləri yoxlayır."""
    base = detect_base(PORTALS[portal])
    print(f"[{portal}] API: {base}", file=sys.stderr)
    now = dt.datetime.now(dt.timezone.utc).replace(tzinfo=None)
    checker = link_ok if check_links else None

    packages, errors = fetch_packages(base, limit, delay)
    rows = [analyze_package(pkg, portal, now, checker) for pkg in packages]
    rows += [error_row(portal, pid, msg) for pid, msg in errors]
    return rows


def summarize(rows: list[dict]) -> dict:
    """Hesabat üçün ümumi göstəriciləri hesablayır."""
    ok_rows = [r for r in rows if not r["error"]]
    total = len(ok_rows)
    return {
        "total": len(rows),
        "checked": total,
        "errors": len(rows) - total,
        "stale": sum(1 for r in ok_rows if r["stale"]),
        "no_description": sum(1 for r in ok_rows if not r["has_description"]),
        "no_license": sum(1 for r in ok_rows if not r["has_license"]),
        "no_resources": sum(1 for r in ok_rows if r["resource_count"] == 0),
    }


# ---------------------------------------------------------------------------
# Çıxış faylları
# ---------------------------------------------------------------------------

def write_csv(rows: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def build_report(results: dict[str, list[dict]], generated_at: str) -> dict:
    """Saytın oxuyacağı sabit strukturlu hesabat (data/report.json)."""
    return {
        "generated_at": generated_at,
        "stale_days": STALE_DAYS,
        "portals": {
            portal: {"summary": summarize(rows), "rows": rows}
            for portal, rows in results.items()
        },
    }


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Açıq məlumat portallarının keyfiyyət monitoru")
    parser.add_argument("--portal", default="all", choices=["all", *PORTALS.keys()],
                        help="all = yalnız təsdiqlənmiş portallar (" + ", ".join(DEFAULT_PORTALS) + ")")
    parser.add_argument("--limit", type=int, default=None, help="Yalnız ilk N dataset (test üçün)")
    parser.add_argument("--check-links", action="store_true", help="Resurs linklərini də yoxla (yavaşdır)")
    parser.add_argument("--delay", type=float, default=1.0, help="Sorğular arasında saniyə gecikmə")
    parser.add_argument("--out", default="data", help="Çıxış qovluğu")
    args = parser.parse_args(argv)

    portals = DEFAULT_PORTALS if args.portal == "all" else [args.portal]
    out_dir = Path(args.out)
    today = dt.datetime.now(dt.timezone.utc).date().isoformat()
    generated_at = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M")

    results: dict[str, list[dict]] = {}
    for portal in portals:
        print(f"[{portal}] yoxlama başlayır...", file=sys.stderr)
        try:
            rows = collect(portal, args.limit, args.check_links, args.delay)
        except Exception as exc:  # bir portalın xətası digərini dayandırmasın
            print(f"[{portal}] yoxlama alınmadı: {exc!r}", file=sys.stderr)
            rows = [error_row(portal, "-", f"yoxlama alınmadı: {exc!r}"[:900])]
        results[portal] = rows
        write_csv(rows, out_dir / "history" / f"{portal}-{today}.csv")
        write_csv(rows, out_dir / f"{portal}-latest.csv")

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "report.json").write_text(
        json.dumps(build_report(results, generated_at), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Hesabat yazıldı: {out_dir / 'report.json'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

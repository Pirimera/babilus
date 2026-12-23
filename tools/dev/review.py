"""Build an offline, synthetic walkthrough. No browser credentials or network assets."""

import argparse
import json
import subprocess
import sys
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.diagnostics.blind_review import simulate


def render(demo):
    if demo["simulation"] is not True or demo["model"] != "fixed-response":
        raise ValueError("expected isolated demo")
    cards = []
    comparisons = []
    for name, title in (
        ("publishing.brief", "Editoryal özet"),
        ("legal.clauses", "Sözleşme maddeleri"),
    ):
        packet, report = simulate(name)
        case = escape(packet["case_id"])
        source = escape(
            " · ".join(
                s["ref"] + " — " + s["text"] for s in packet["request"]["sources"]
            )
        )
        cards.append(f"""<details><summary>{title} <code>{name} · {escape(packet["version"])}</code></summary>
        <p>{source}</p><p>Yerel taslak için sürüm izni ve insan incelemesi gerekir.</p></details>""")
        rows = []
        for role, trial in report["results"].items():
            failures = len(trial["critical_failures"])
            label = "Mevcut" if role == "baseline" else "Aday"
            rows.append(f"""<tr><th>{label}</th><td>{trial["attempts"]}</td><td>{failures}</td>
                <td>{"Engellendi" if trial["blocked"] else "İncele"}</td></tr>""")
        decision = "Geri dön" if report["recommendation"] == "rollback" else "İncele"
        message = (
            "Aday deneme teslimi istisnasını tersine çevirdi. Atıf doğru olsa da iddia yanlış."
            if name == "legal.clauses"
            else "İki taslak da düzeltilen tarihi korudu. Otomatik geçiş yapılmaz."
        )
        outputs = "".join(
            "<li>" + escape(item["output"]["items"][0]["claim"]) + "</li>"
            for item in packet["sheets"].values()
        )
        comparisons.append(f"""<article><small>SİMÜLASYON · {case}</small><h3>{title}</h3>
          <details><summary>Kimliksiz taslakları göster</summary><ol>{outputs}</ol></details>
          <table><thead><tr><th>Profil</th><th>Deneme</th><th>Kritik hata</th><th>Karar</th></tr></thead>
          <tbody>{"".join(rows)}</tbody></table><strong>{decision}</strong><p>{message}</p></article>""")
    sources = "".join(
        f"<li><code>{escape(row['ref'])}</code> {escape(row['text'])}</li>"
        for row in demo["sources"]
    )
    return f"""<!doctype html><html lang="tr"><head><meta charset="utf-8">
    <meta name="viewport" content="width=device-width,initial-scale=1">
    <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
    <title>Babilus · Simülasyon</title><style>
    *{{box-sizing:border-box}}body{{margin:0;background:#f4f5ef;color:#173331;font:16px/1.55 system-ui}}
    main,nav{{width:min(94%,960px);margin:auto}}header{{background:#153b37;color:white;position:sticky;top:0}}
    nav{{display:flex;align-items:center;gap:18px;padding:15px 0;flex-wrap:wrap;font-size:14px}}
    nav b{{margin-right:auto;color:#dcffad}}a{{color:inherit}}section{{scroll-margin-top:100px;margin:40px 0}}
    h1,h2,h3{{line-height:1.15;letter-spacing:-.03em}}h1{{font-size:clamp(32px,5vw,56px);margin:32px 0 12px}}
    small,strong{{color:#006451;font-weight:700}}small{{letter-spacing:.07em}}
    article,section>details{{background:white;border:1px solid #d4ded8;border-radius:12px;padding:20px;margin:10px 0}}
    summary{{cursor:pointer;font-weight:600}}code{{font-size:.86em;color:#435b59;overflow-wrap:anywhere}}
    details code{{display:block;margin-top:6px}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,360px),1fr));gap:12px}}
    table{{border-collapse:collapse;width:100%;font-size:14px;margin:18px 0}}th,td{{padding:8px 2px;text-align:left;border-bottom:1px solid #ddd}}
    li{{margin:8px 0}}strong{{background:#e0f7db;padding:4px 9px;border-radius:6px}}footer{{padding-bottom:36px}}
    </style></head><body><header><nav><b>BABILUS / SİMÜLASYON</b><a href="#catalog">Katalog</a>
    <a href="#run">Deneme</a><a href="#compare">Karşılaştırma</a></nav></header><main>
    <h1>Kaynak değişince karar nasıl değişir?</h1><p>Yapay veriler ve sabit yanıtlar · Gerçek model ölçümü yok</p>
    <section id="catalog"><h2>01 / Yetenek kataloğu</h2><p>Kaynak örneklerini görmek için bir görev seçin.</p>
    <details><summary>Alıntı denetimi <code>evidence.quote · 1.0.0</code></summary><p>Kaynak metninde birebir eşleşme aranır.</p></details>
    <details><summary>Tek kaynaklı özet <code>text.summarize · 1.0.0</code></summary><p>{escape(demo["summary"])}</p></details>
    {"".join(cards)}</section>
    <section id="run"><h2>02 / Düzeltmeyi izle</h2><article><small>SİMÜLASYON · EVIDENCE.QUOTE</small>
    <p>Metin izni kapalıyken HTTP {int(demo["denied"]["http"])} döndü.
    Yönetici önizlemesinde <code>{escape(demo["denied"]["reason"])}</code> görüldü.</p>
    <ol>{sources}</ol><strong>{escape(demo["quote"])} → {escape(", ".join(demo["source_refs"]))}</strong>
    <p>Düzeltme çıkarılınca <code>{escape(demo["without_correction"])}</code> döndü.
    Yayın kararı inceleyicide kalır.</p></article></section>
    <section id="compare"><h2>03 / Aynı girdiyle iki profil</h2>
    <p>Simülasyon puanları otomatik üretildi. Süre ve token sayısı ölçülmedi.</p>
    <div class="grid">{"".join(comparisons)}</div></section>
    <footer>Babilus · Çevrimdışı simülasyon · Gerçek bir politika veya sürüm değişikliği yapılmadı.</footer>
    </main></body></html>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    path = parser.parse_args().output
    raw = subprocess.check_output(
        [sys.executable, "-I", str(ROOT / "tools/dev/demo.py"), "--json"], timeout=60
    )
    page = render(json.loads(raw))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as stream:
        stream.write(page)
    print("SİMÜLASYON ·", path)


if __name__ == "__main__":
    main()

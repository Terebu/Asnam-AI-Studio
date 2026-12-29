"""Safe, self-contained Markdown-free HTML / JSON / text exports."""
import collections,html,json,re
from pathlib import Path
from .model import LEVELS
RANK={x:i for i,x in enumerate(LEVELS)}
def ordered(report):
    return sorted(report.findings,key=lambda f:(RANK[f.severity],f.platform,f.file,f.line or 0,f.check))
def groups(report):
    grouped=collections.defaultdict(list)
    for f in report.findings:
        origins=f.evidence.get("origins",[])
        if f.check=="loader-path-invalid" and origins:
            root=next((x for x in reversed(origins) if x.get("operation","").endswith(".relpath")),origins[-1])
            key=(root.get("source_file"),root.get("line"),root.get("operation"))
            grouped[key].append(f)
    return [{"producer":k[0],"line":k[1],"operation":k[2],"affected_reports":len(v),
             "scenarios":sorted({f.evidence.get("scenario","") for f in v}),"critical":sum(f.severity=="CRITICAL" for f in v)} for k,v in grouped.items()]
def payload(report):
    v=report.to_dict();v["root_cause_groups"]=groups(report);return v
def render_txt(report):
    data=payload(report)
    h=["ASNAM Mobile Compatibility Checker v0.1","Источник: "+report.source,
       "Целевые платформы: "+report.settings.platform+" | Ren'Py "+report.settings.renpy,
       "Проверка завершена в пределах модели: "+str(report.complete),
       "Результаты: "+", ".join(f"{k}={v}" for k,v in report.counts().items()),
       "ВАЖНО: статический анализ и модель файловой системы; не эмуляция iOS и не сертификат совместимости.",""]
    for g in data["root_cause_groups"]:
        h.append(f"Связанные ошибки одной причины: {g['producer']}:{g['line']} ({g['operation']}) — {g['affected_reports']} сообщений, {g['critical']} критических.")
    h.extend(["","Сводка моделей:"])
    for s in report.stats.get("scenarios",[]):
        h.append(f"{s['scenario']}: найдено={s['resolved']}; ошибки/не найдено={s['failed']}; неизвестно={s['unknown']}")
    for f in ordered(report):
        h.extend(["",f"{f.severity} | {f.platform} | {f.check} | {f.file}:{f.line or '-'} | {f.confidence}",f.reason,f.recommendation])
        if f.evidence:h.append(json.dumps(f.evidence,ensure_ascii=False,sort_keys=True))
    h.extend(["","Журнал:"]+report.log)
    return "\n".join(h)+"\n"
def render_html(report):
    esc=lambda x:html.escape(str(x),quote=True)
    data=payload(report)
    cards="".join(f'<div class="card {esc(k.lower())}"><b>{v}</b><span>{esc(k)}</span></div>' for k,v in report.counts().items())
    root_rows="".join(f"<li><code>{esc(g['producer'])}:{esc(g['line'])}</code> — {esc(g['operation'])}; {g['affected_reports']} связанных сообщений ({g['critical']} CRITICAL). Сценарии: {esc(', '.join(g['scenarios']))}</li>" for g in data["root_cause_groups"])
    sims="".join(f"<tr><td>{esc(s['scenario'])}</td><td>{s['resolved']}</td><td>{s['failed']}</td><td>{s['unknown']}</td></tr>" for s in report.stats.get("scenarios",[]))
    rows=[]
    for f in ordered(report):
        e=esc(json.dumps(f.evidence,ensure_ascii=False,indent=2))
        rows.append(f'<tr class="{esc(f.severity.lower())}"><td>{esc(f.severity)}</td><td>{esc(f.platform)}</td><td>{esc(f.check)}</td><td><code>{esc(f.file)}:{esc(f.line or "-")}</code></td><td>{esc(f.confidence)}</td><td>{esc(f.reason)}<p>{esc(f.recommendation)}</p><details><summary>Доказательства</summary><pre>{e}</pre></details></td></tr>')
    return f"""<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>AMCC • Report</title>
<style>body{{margin:0;background:#111318;color:#e4e6eb;font:15px system-ui,sans-serif}}main{{max-width:1450px;margin:auto;padding:28px}}h1,h2{{color:#eac67a}}h1{{font-size:30px}}.brand{{letter-spacing:.18em;color:#baa16c}}.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(120px,1fr));gap:10px}}.card{{background:#232630;padding:14px;border:1px solid #444;border-radius:8px;display:flex;flex-direction:column}}.card b{{font-size:26px}}.critical{{color:#ff6969}}.error{{color:#ff9b80}}.warning{{color:#e8c378}}.pass{{color:#90d9aa}}.unverified{{color:#9baed9}}.notice{{border-left:4px solid #d5aa52;padding:12px;background:#232630}}.scroll{{overflow:auto}}table{{border-collapse:collapse;width:100%;margin-bottom:20px}}td,th{{border-bottom:1px solid #383b43;text-align:left;padding:9px;vertical-align:top}}th{{background:#252833;position:sticky;top:0}}td p,td pre{{color:#d8dce2}}code,pre{{overflow-wrap:anywhere;white-space:pre-wrap;font-size:12px}}summary{{cursor:pointer}}@media(max-width:600px){{main{{padding:12px}}table{{min-width:800px}}}}</style></head>
<body><main><p class="brand">ASNAM / TECHNOLOGY FIRST</p><h1>Mobile Compatibility Checker 0.1</h1>
<p><strong>Источник:</strong> {esc(report.source)}<br><strong>Ren'Py:</strong> {esc(report.settings.renpy)} | <strong>Платформа:</strong> {esc(report.settings.platform)} | <strong>Полнота статической проверки:</strong> {esc(report.complete)}</p>
<p class="notice">Это статический анализ и моделирование путей. Реальный iPhone, Android, графические драйверы и декодеры не проверялись. UNVERIFIED требует дополнительной проверки.</p>
<div class="cards">{cards}</div><h2>Группы первопричин</h2><ul>{root_rows or '<li>Связанные ошибки relpath не обнаружены моделированием.</li>'}</ul>
<h2>Модели загрузчика</h2><div class="scroll"><table><thead><tr><th>Сценарий</th><th>Найдено</th><th>Некорректно/не найдено</th><th>Неизвестно</th></tr></thead><tbody>{sims}</tbody></table></div>
<h2>Обнаруженные проблемы</h2><div class="scroll"><table><thead><tr><th>Уровень</th><th>Платформа</th><th>Проверка</th><th>Файл и строка</th><th>Достоверность</th><th>Причина, рекомендация и данные</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div>
<h2>Статистика и журнал</h2><details><summary>Полные данные выполнения</summary><pre>{esc(json.dumps(report.stats,ensure_ascii=False,indent=2))}</pre></details><pre>{esc(chr(10).join(report.log))}</pre></main></body></html>"""
def export(report,path,fmt=None):
    p=Path(path).resolve();source=Path(report.source).resolve()
    if p==source or source.is_dir() and p.is_relative_to(source):
        raise ValueError("Report must be saved outside the scanned project")
    if report.settings.base_game:
        base=Path(report.settings.base_game).resolve()
        if p==base or base.is_dir() and p.is_relative_to(base):raise ValueError("Report must be saved outside the base game")
    if report.settings.sdk:
        sdk=Path(report.settings.sdk).resolve()
        if p.is_relative_to(sdk):raise ValueError("Report must be saved outside the SDK")
    fmt=fmt or p.suffix.lower().lstrip(".")
    renderers={"json":lambda r:json.dumps(payload(r),ensure_ascii=False,indent=2)+"\n","txt":render_txt,"html":render_html}
    if fmt not in renderers:raise ValueError("Unsupported report format")
    p.parent.mkdir(parents=True,exist_ok=True)
    with p.open("x",encoding="utf-8",newline="\n") as f:f.write(renderers[fmt](report))
    return p

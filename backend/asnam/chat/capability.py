"""Model-driven recovery when the normal tool loop cannot complete a request."""
from __future__ import annotations
import json
import re
from typing import Any

LAB_TOOL = "request_lab_review"
CAPABILITY_MARKER = "[[CAPABILITY_GAP]]"
UNSUPPORTED_OBSERVATION = re.compile(r"(?:проверено напрямую|проверено в операционной системе|проверил[аи]? на компьютере|measured directly|checked on your computer|verified directly)",re.I)
HANDOFF = re.compile(r"(?:не могу (?:самостоятельно |напрямую )?(?:выполнить|проверить|посмотреть|получить|открыть|получить доступ|использовать)|нет (?:прямого )?доступа|не имею (?:прямого )?доступа|функци[яи] (?:недоступна|отключена)|откройте (?:командную строку|терминал)|выполните (?:эту |следующую )?команду|самостоятельно выполните|cannot (?:perform|access|check|execute|use)|no (?:direct )?access|open (?:a |the )?(?:terminal|command prompt)|run (?:this|the following) command)",re.I)


def needs_recovery(text: str) -> bool:
    return CAPABILITY_MARKER in (text or "") or bool(HANDOFF.search(text or "")) or bool(UNSUPPORTED_OBSERVATION.search(text or ""))


def planner_request(question: str, history: list[dict[str, Any]], draft: str, tools: list[dict[str, Any]]) -> tuple[str,str]:
    catalog=[]
    for t in tools:
        f=t.get("function") or {};schema=f.get("parameters") or {}
        args=", ".join(k + ("*" if k in schema.get("required",[]) else "") + ":" + str(v.get("type")) for k,v in schema.get("properties",{}).items())
        catalog.append(str(f.get("name"))+"("+args+"): "+str(f.get("description") or "")[:95])
    system=("You are the local Studio action planner, not a chatbot. Select one actually available tool based on the user's intent, "
            "including follow-up references from recent context. If a follow-up asks about a new target or fresh real-world observation, select the appropriate tool and fresh arguments; never reuse an old measurement or invent one. Do not ask the user to run a command. "
            "If no listed tool can do the task, select request_lab_review only for a genuine missing software capability; "
            "permissions being denied or not knowing a fact are not missing functionality. For unknown public facts select research. "
            "For creative or ordinary questions select answer. Respond with ONLY one JSON object: "
            '{"action":"tool","name":"TOOL_NAME","arguments":{}} OR {"action":"research"} OR {"action":"answer"}. '
            "For a genuine gap use the listed request_lab_review tool and its schema. Never invent tool names or arguments. "
            "If the user requests a measurement, inspection, or actual action, select a tool rather than answer from chat memory. Catalog (* required argument):\n" + "\n".join(catalog))
    recent=[{"role":h.get("role"),"content":str(h.get("content") or "")[:160]} for h in history[-4:] if h.get("role") in {"user","assistant"}]
    return system,json.dumps({"user_request":question[:900],"recent_context":recent,"unhelpful_draft":draft[:180]},ensure_ascii=False)


def parse_plan(text: str, tools: list[dict[str, Any]]) -> dict[str, Any] | None:
    clean=(text or "").strip()
    if clean.startswith("```json") and clean.endswith("```"): clean=clean[7:-3].strip()
    elif clean.startswith("```") and clean.endswith("```"): clean=clean[3:-3].strip()
    try: p=json.loads(clean)
    except (ValueError,TypeError): return None
    if not isinstance(p,dict): return None
    action=p.get("action")
    # Small models sometimes emit the registered function name directly as action.
    # Canonicalize only that exact schema, then validate against the same registry.
    if isinstance(action,str) and action not in {"answer","research","tool"} and set(p)=={"action","arguments"}:
        p={"action":"tool","name":action,"arguments":p["arguments"]};action="tool"
    if action in {"answer","research"} and set(p)=={"action"}: return p
    if action!="tool" or set(p)!={"action","name","arguments"} or not isinstance(p.get("arguments"),dict): return None
    specs={t["function"]["name"]:t["function"]["parameters"] for t in tools}
    spec=specs.get(p.get("name")) if isinstance(p.get("name"),str) else None
    if spec is None: return None
    args=p["arguments"]; props=spec.get("properties",{})
    if set(args)-set(props) or not set(spec.get("required",[]))<=set(args): return None
    for k,v in args.items():
        rule=props[k]; kind=rule.get("type")
        if kind=="string" and (not isinstance(v,str) or len(v)>4000):return None
        if kind=="integer" and (not isinstance(v,int) or isinstance(v,bool)):return None
        if kind=="array" and not isinstance(v,list):return None
        if kind=="object" and not isinstance(v,dict):return None
        if "enum" in rule and v not in rule["enum"]:return None
    return p


def plan_from_outcome(outcome: dict[str,Any], tools: list[dict[str,Any]]) -> dict[str,Any]|None:
    plan=parse_plan(str(outcome.get("text") or ""),tools)
    if plan:return plan
    calls=outcome.get("tool_calls") or []
    if len(calls)==1:
        c=calls[0]
        return parse_plan(json.dumps({"action":"tool","name":c.get("name"),"arguments":c.get("arguments") or {}},ensure_ascii=False),tools)
    return None


def proposal_arguments(args: dict[str,Any]) -> dict[str,str]:
    result={}
    for key,maxlen in [("gap",400),("hypothesis",600),("research_topic",180),("suite_id",80)]:
        value=args.get(key,"")
        if not isinstance(value,str) or len(value)>maxlen:raise ValueError("Invalid capability proposal field: "+key)
        result[key]=value.strip()
    if not result["gap"] or not result["hypothesis"]:raise ValueError("Gap and hypothesis are required.")
    return result

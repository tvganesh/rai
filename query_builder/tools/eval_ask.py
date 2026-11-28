"""Score a model on plain-English questions: a local one through Ollama, or Claude. Needs the data (warehouse), and
Ollama running or an Anthropic API key (ANTHROPIC_API_KEY). A Claude run is billed: about 71 short requests.

    .venv/bin/python query_builder/tools/eval_ask.py gemma4:26b            # score it
    .venv/bin/python query_builder/tools/eval_ask.py claude-opus-5-5       # score Claude (any claude-* model id)
    .venv/bin/python query_builder/tools/eval_ask.py gemma4:26b --write    # and refresh docs/Tested_questions.md
                                                                             # and the Ask box's tested-questions list

Each question has a check on the spec that comes back (right numbers, categories, filters, calculation).
Re-run after changing the prompt in ask.py or semantic_model.json, or to try another model.
"""
import os, sys, time, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from envfile import load_env
load_env()   # ANTHROPIC_API_KEY etc. from the project's .env
from compiler import Compiler, discover_values, load_model
from server import open_db
from ask import Asker, ClaudeBackend, OllamaBackend, AskError

S = lambda o: o["spec"] or {}
show = lambda o, *m: set(m) <= set(S(o).get("show", []))
by = lambda o, *d: set(d) <= set(S(o).get("by", []))
flt = lambda o, k, *v: set(v) <= set(S(o).get("filters", {}).get(k, []))
calc = lambda o, t: (S(o).get("calc") or {}).get("type") == t
byx = lambda o, *d: set(d) == set(S(o).get("by", []))
only = lambda o, k, *v: set(v) == set(S(o).get("filters", {}).get(k, []))
Y3 = ("2011-12", "2017-18", "2023-24")
W3 = ("casual_workers", "regular_workers", "self_employed")
ok = lambda o: o["spec"] is not None and o["problem"] is None

# Groups, in the order the doc and the Ask box's "Tested questions" list show them. N: questions that can't be
# answered or combined; they check the refusal and are left out of the Ask box.
L, SCH, LS, Y, CH, MAP, C, R, N = "Labour market", "Schools", "Labour market and schools together", \
    "Trends over the years", "Change between two years", "Best on a map", "Counts of people", "Shares and ratios", \
    "Can't be answered or combined"
GROUPS = [L, SCH, LS, Y, CH, MAP, C, R, N]
mapped = lambda o, geo: o["display"] == "map" and by(o, geo)   # a map is drawn only when the chart is 'map'


CASES = [
 (L, "youth unemployment by region, women vs men", lambda o: ok(o) and show(o,"unemployment_rate") and by(o,"region","sex") and flt(o,"age_group","15-29")),
 (CH, "How has women's participation changed since 2017-18?", lambda o: ok(o) and show(o,"lfpr") and calc(o,"change") and flt(o,"sex","Female") and S(o)["calc"].get("from")=="2017-18"),
 (R, "what share of students go to private schools in each state", lambda o: ok(o) and show(o,"enrolment") and by(o,"state","management") and calc(o,"share")),
 (SCH, "class sizes by school level", lambda o: ok(o) and show(o,"pupil_teacher_ratio") and by(o,"school_level")),
 (L, "top 5 states with the highest unemployment", lambda o: ok(o) and show(o,"unemployment_rate") and by(o,"state") and S(o).get("top")==5 and (S(o).get("sort") or {}).get("dir")=="desc"),
 (Y, "female unemployment over time", lambda o: ok(o) and show(o,"unemployment_rate") and by(o,"year") and flt(o,"sex","Female")),
 (L, "which states have female labour force participation below 30%", lambda o: ok(o) and show(o,"lfpr") and by(o,"state") and flt(o,"sex","Female") and any(c["op"] in ("<","<=") and c["value"]==30 for c in S(o).get("conditions",[]))),
 (N, "average wages by state", lambda o: o["spec"] is None),
 (L, "rural vs urban unemployment in Kerala", lambda o: ok(o) and show(o,"unemployment_rate") and by(o,"sector") and flt(o,"state","Kerala")),
 (SCH, "how many teachers are there in government schools in Bihar", lambda o: ok(o) and show(o,"teachers") and flt(o,"state","Bihar") and set(S(o).get("filters",{}).get("management",[])) & {"State Government","Central Government"}),
 (L, "unemployment among graduates by social group", lambda o: ok(o) and show(o,"unemployment_rate") and by(o,"social_group") and flt(o,"education","Graduate and Above")),
 (L, "casual labour share for women in the east, by state", lambda o: ok(o) and show(o,"casual_share") and by(o,"state") and flt(o,"sex","Female") and flt(o,"region","East")),
 (MAP, "map of pupil teacher ratio", lambda o: ok(o) and show(o,"pupil_teacher_ratio") and (by(o,"state") or by(o,"region")) and o["display"]=="map"),
 (LS, "unemployment and pupil teacher ratio by state", lambda o: ok(o) and show(o,"unemployment_rate","pupil_teacher_ratio") and by(o,"state")),
 (CH, "where did unemployment fall the most between 2011-12 and 2023-24", lambda o: ok(o) and show(o,"unemployment_rate") and calc(o,"change") and S(o)["calc"].get("from")=="2011-12" and (S(o).get("sort") or {}).get("dir")=="asc"),
 (SCH, "number of girls schools by state", lambda o: ok(o) and show(o,"schools") and by(o,"state") and flt(o,"school_type","Girls")),
 (L, "how many unemployed young men are there in UP", lambda o: ok(o) and show(o,"unemployed") and flt(o,"sex","Male") and flt(o,"age_group","15-29") and flt(o,"state","Uttar Pradesh")),
 (L, "labour force participation by education for SC women in rural areas", lambda o: ok(o) and show(o,"lfpr") and by(o,"education") and flt(o,"social_group","SC") and flt(o,"sex","Female") and flt(o,"sector","Rural")),
 (N, "worker population ratio by school management", lambda o: o["spec"] is None or o["problem"] is None),   # can't be combined: must not come back broken
 (L, "states where more than half of workers are self-employed", lambda o: ok(o) and show(o,"self_employed_share") and by(o,"state") and any(c["op"] in (">",">=") and c["value"]==50 for c in S(o).get("conditions",[]))),
 # --- 8 questions written after the prompt was tuned
 (L, "jobless rate for ST youth in the north east", lambda o: ok(o) and show(o,"unemployment_rate") and flt(o,"social_group","ST") and flt(o,"age_group","15-29") and (flt(o,"region","North East") or by(o,"region"))),
 (Y, "compare men and women's work participation in Tamil Nadu since 2004-05", lambda o: ok(o) and (show(o,"wpr") or show(o,"lfpr")) and by(o,"sex") and flt(o,"state","Tamil Nadu") and (calc(o,"change") or by(o,"year"))),
 (SCH, "biggest 10 states by school enrolment", lambda o: ok(o) and show(o,"enrolment") and by(o,"state") and S(o).get("top")==10),
 (SCH, "how many schools are there in each region, rural and urban", lambda o: ok(o) and show(o,"schools") and by(o,"region","sector")),
 (Y, "regular salaried jobs share for urban graduates over the years", lambda o: ok(o) and show(o,"regular_share") and by(o,"year") and flt(o,"sector","Urban") and flt(o,"education","Graduate and Above")),
 (SCH, "states where the pupil teacher ratio in secondary schools is above 30", lambda o: ok(o) and show(o,"pupil_teacher_ratio") and by(o,"state") and flt(o,"school_level","Secondary") and any(c["value"]==30 for c in S(o).get("conditions",[]))),
 (N, "what is the crime rate in Delhi", lambda o: o["spec"] is None),
 (R, "percentage of India's unemployed who live in each state", lambda o: ok(o) and show(o,"unemployed") and by(o,"state") and calc(o,"share")),
 (R, "What is the percentage of non-worker, regular worker, unemployed and self-emploted to the total population", lambda o: ok(o) and show(o,"non_workers","regular_workers","unemployed","self_employed","population") and calc(o,"ratio") and S(o)["calc"].get("to")=="population" and S(o)["calc"].get("as")=="percent"),
 (C, "how many casual workers are there in each state", lambda o: ok(o) and show(o,"casual_workers") and by(o,"state")),
 (R, "share of women who are not in the labour force, by state", lambda o: ok(o) and by(o,"state") and flt(o,"sex","Female") and (show(o,"lfpr") or (calc(o,"ratio") and S(o)["calc"].get("of")=="non_workers" and S(o)["calc"].get("to")=="population"))),
 (R, "the ratio of casual worker to regular worker in each state", lambda o: ok(o) and calc(o,"ratio") and by(o,"state") and S(o)["calc"].get("of")=="casual_workers" and S(o)["calc"].get("to")=="regular_workers"),
 (R, "students enrolled per person aged 15-29, by state", lambda o: ok(o) and calc(o,"ratio") and show(o,"enrolment","population") and by(o,"state") and S(o)["calc"].get("of")=="enrolment"),
 (R, "unemployed people as a percentage of workers among women, by region", lambda o: ok(o) and calc(o,"ratio") and S(o)["calc"].get("of")=="unemployed" and S(o)["calc"].get("to")=="workers" and S(o)["calc"].get("as")=="percent" and by(o,"region") and flt(o,"sex","Female")),
 (C, "show me the counts of casual workers, regular workers and self-employed in the years 2011-12, 2017-18 and 2023-24", lambda o: ok(o) and show(o,*W3) and byx(o,"year") and only(o,"year",*Y3)),
 (C, "show me the counts of SC, ST, OBC among casual workers, regular workers and self-employed in the years 2011-12, 2017-18 and 2023-24", lambda o: ok(o) and show(o,*W3) and byx(o,"year","social_group") and only(o,"year",*Y3) and only(o,"social_group","SC","ST","OBC")),
 (C, "show me the counts of SC, ST, OBC men and women among casual workers, regular workers and self-employed in 2011-12, 2017-18 and 2023-24", lambda o: ok(o) and show(o,*W3) and byx(o,"year","social_group","sex") and only(o,"year",*Y3) and only(o,"social_group","SC","ST","OBC")),
 (C, "show me the counts of SC, ST, OBC in rural and urban India in the years 2011-12, 2017-18, 2023-24", lambda o: ok(o) and S(o)["show"]==["population"] and byx(o,"year","social_group","sector") and only(o,"year",*Y3) and only(o,"social_group","SC","ST","OBC")),
 (C, "SC, ST and OBC men and women in rural and urban areas: casual workers, regular workers and self-employed in 2011-12, 2017-18 and 2023-24", lambda o: ok(o) and show(o,*W3) and byx(o,"year","social_group","sex","sector") and only(o,"year",*Y3) and only(o,"social_group","SC","ST","OBC")),
 # one table at a time, and across tables (labour + schools)
 (Y, "how has India's labour force participation changed since 1999-00", lambda o: ok(o) and show(o,"lfpr") and byx(o,"year") and len(S(o)["filters"].get("year") or Y3) >= 3),   # every year, not just the two ends
 (L, "female unemployment by education level in India", lambda o: ok(o) and show(o,"unemployment_rate") and byx(o,"education") and flt(o,"sex","Female")),
 (Y, "how has the employment rate changed in UP over the years", lambda o: ok(o) and show(o,"wpr") and by(o,"year") and only(o,"state","Uttar Pradesh")),
 (L, "unemployment among graduates in each state", lambda o: ok(o) and show(o,"unemployment_rate") and by(o,"state") and only(o,"education","Graduate and Above")),
 (SCH, "number of teachers in private unaided schools in each state", lambda o: ok(o) and show(o,"teachers") and by(o,"state") and only(o,"management","Private Unaided")),
 (SCH, "pupil teacher ratio in rural higher secondary schools, by state", lambda o: ok(o) and show(o,"pupil_teacher_ratio") and by(o,"state") and only(o,"school_level","Higher Secondary") and only(o,"sector","Rural")),
 (C, "casual workers by region", lambda o: ok(o) and show(o,"casual_workers") and byx(o,"region")),
 (LS, "compare youth unemployment with students per school in each state", lambda o: ok(o) and show(o,"unemployment_rate","students_per_school") and by(o,"state") and only(o,"age_group","15-29")),
 (LS, "female labour force participation and number of schools, rural vs urban", lambda o: ok(o) and show(o,"lfpr","schools") and byx(o,"sector") and flt(o,"sex","Female")),
 (L, "unemployment rate in states vs union territories", lambda o: ok(o) and show(o,"unemployment_rate") and byx(o,"state_status")),
 (SCH, "pupil teacher ratio in each union territory", lambda o: ok(o) and show(o,"pupil_teacher_ratio") and by(o,"state") and only(o,"state_status","Union territory")),
 (LS, "female LFPR and teachers in states and UTs", lambda o: ok(o) and show(o,"lfpr","teachers") and by(o,"state_status") and flt(o,"sex","Female")),
 # trends year by year (line charts; the Trend line box fits a straight line)
 (Y, "female labour force participation in India over the years", lambda o: ok(o) and show(o,"lfpr") and byx(o,"year") and only(o,"sex","Female")),
 (Y, "trend in youth unemployment, rural vs urban", lambda o: ok(o) and show(o,"unemployment_rate") and byx(o,"year","sector") and only(o,"age_group","15-29")),
 (Y, "how has the casual labour share changed over the years for men and women", lambda o: ok(o) and show(o,"casual_share") and byx(o,"year","sex") and not calc(o,"change")),
 (Y, "unemployment rate of graduates over time", lambda o: ok(o) and show(o,"unemployment_rate") and byx(o,"year") and only(o,"education","Graduate and Above")),
 (Y, "labour force participation in Kerala and Bihar over the years", lambda o: ok(o) and show(o,"lfpr") and byx(o,"year","state") and only(o,"state","Kerala","Bihar")),
 (Y, "number of workers in India over the years", lambda o: ok(o) and show(o,"workers") and byx(o,"year")),
 (Y, "trend in the self-employed share among SC, ST and OBC", lambda o: ok(o) and show(o,"self_employed_share") and byx(o,"year","social_group") and only(o,"social_group","SC","ST","OBC")),
 # change between two years (a change calculation; on a map it uses the blue-red scale)
 (CH, "which states saw the biggest rise in female labour force participation between 2017-18 and 2023-24", lambda o: ok(o) and show(o,"lfpr") and by(o,"state") and calc(o,"change") and only(o,"sex","Female") and S(o)["calc"].get("from")=="2017-18" and (S(o).get("sort") or {}).get("dir")=="desc"),
 (CH, "change in unemployment rate by social group between 2011-12 and 2023-24", lambda o: ok(o) and show(o,"unemployment_rate") and byx(o,"social_group") and calc(o,"change") and S(o)["calc"].get("from")=="2011-12"),
 (CH, "how much did the number of casual workers change between 2004-05 and 2023-24, rural vs urban", lambda o: ok(o) and show(o,"casual_workers") and byx(o,"sector") and calc(o,"change") and S(o)["calc"].get("from")=="2004-05"),
 (CH, "where did youth unemployment fall the most since 2017-18", lambda o: ok(o) and show(o,"unemployment_rate") and by(o,"state") and calc(o,"change") and only(o,"age_group","15-29") and (S(o).get("sort") or {}).get("dir")=="asc"),
 # questions about places, best seen on a map of India
 (MAP, "map of female labour force participation by state", lambda o: ok(o) and show(o,"lfpr") and mapped(o,"state") and only(o,"sex","Female")),
 (MAP, "unemployment rate across the states of India", lambda o: ok(o) and show(o,"unemployment_rate") and mapped(o,"state")),
 (MAP, "What was the pupil–teacher ratio in all schools in 2024-25, for each state?", lambda o: ok(o) and show(o,"pupil_teacher_ratio") and mapped(o,"state")),
 (MAP, "casual labour share by region, on a map", lambda o: ok(o) and show(o,"casual_share") and mapped(o,"region")),
 (MAP, "map of youth unemployment by state, women and men side by side", lambda o: ok(o) and show(o,"unemployment_rate") and mapped(o,"state") and by(o,"sex") and only(o,"age_group","15-29")),
 (MAP, "map of pupil teacher ratio in state government schools, by state", lambda o: ok(o) and show(o,"pupil_teacher_ratio") and mapped(o,"state") and only(o,"management","State Government")),
 (MAP, "worker population ratio of SC women in each state", lambda o: ok(o) and show(o,"wpr") and mapped(o,"state") and only(o,"sex","Female") and only(o,"social_group","SC")),
 (MAP, "how has unemployment changed in each state since 2017-18, on a map", lambda o: ok(o) and show(o,"unemployment_rate") and mapped(o,"state") and calc(o,"change")),
 (N, "teachers and unemployment rate over the years", lambda o: o["spec"] is None or o["problem"] is None),   # can't be combined by year: must not come back broken
]



def describe(o, m):
    """What a question became, in words: Show ... · by ... · for ... (plus any calculation, condition, sort)."""
    if o.get("error"):
        return f"Error: {o['error']}"
    if o["spec"] is None:
        return f"Not answered: {o.get('note') or 'no fields fit'}"
    sp, M, D = o["spec"], m["measures"], m["dimensions"]
    lab = lambda i: M[i]["label"] if i in M else D[i]["label"] if i in D else i
    val = lambda d, v: D.get(d, {}).get("value_labels", {}).get(v, v)
    parts = ["Show " + ", ".join(lab(x) for x in sp["show"])]
    if sp.get("by"):
        parts.append("by " + ", ".join(lab(x) for x in sp["by"]))
    if sp.get("filters"):
        parts.append("for " + "; ".join(f"{lab(d)} = {', '.join(val(d, v) for v in vs)}" for d, vs in sp["filters"].items()))
    c = sp.get("calc") or {}
    if c.get("type") == "change":
        parts.append(f"change {c.get('from', 'default')} to {c.get('to', 'latest')}")
    elif c.get("type") == "share":
        parts.append(f"share across {lab(c.get('across', ''))}" if c.get("across") else "share of total")
    elif c.get("type") == "ratio":
        parts.append(f"{lab(c.get('of', ''))} {'as % of' if c.get('as') == 'percent' else '÷'} {lab(c.get('to', ''))}")
    for k in sp.get("conditions") or []:
        parts.append(f"where {lab(k['measure'])} {k['op']} {k['value']:g}")
    if sp.get("top"):
        parts.append(f"top {sp['top']}")
    # the chart the app draws: a map needs State or Region in 'by', a line needs Year
    d = o.get("display")
    if (d == "map" and {"state", "region"} & set(sp.get("by") or [])) or (d == "line" and "year" in (sp.get("by") or [])) \
            or d in ("bar", "scatter"):
        parts.append(f"{d} chart")
    text = " · ".join(parts)
    return text + (f" (can't run: {o['problem']})" if o.get("problem") else "")


def write_outputs(name, results, passed, median, m):
    """docs/Tested_questions.md (every question and what it became) and static/tested_questions.json (the
    questions that passed and give a result, for the Ask box's list)."""
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    day = time.strftime("%Y-%m-%d")
    md = ["# Tested questions", "",
          f"The plain-English questions used to check the Ask box, and what `{name}` turned each one into. "
          f"Last run: {day}, **{passed} / {len(results)} correct**, median {median:.1f} s a question.", "",
          "Each question has a check on the returned question spec (the right numbers, categories, filters and "
          "calculation); see `query_builder/tools/eval_ask.py`. To run them again and refresh this page and the "
          "Ask box's *Tested questions* list:", "",
          "```sh", f".venv/bin/python query_builder/tools/eval_ask.py {name} --write", "```", "",
          "Questions in *Can't be answered or combined* check that the app says so instead of returning something "
          "broken; they are not in the Ask box's list.", ""]
    listed = []
    for g in GROUPS:
        rows = [r for r in results if r["group"] == g]
        if not rows:
            continue
        md += [f"## {g}", "", "| | Question | Becomes |", "|---|---|---|"]
        for r in rows:
            md.append(f"| {'✓' if r['pass'] else '✗'} | {r['q'].replace('|', '/')} | {describe(r['out'], m).replace('|', '/')} |")
        md.append("")
        good = [r["q"] for r in rows if r["pass"] and g != N]
        if good:
            listed.append({"group": g, "questions": good})
    with open(os.path.join(root, "docs", "Tested_questions.md"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(md))
    with open(os.path.join(root, "query_builder", "static", "tested_questions.json"), "w", encoding="utf-8") as fh:
        json.dump({"model": name, "date": day, "groups": listed}, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    print(f"wrote docs/Tested_questions.md and query_builder/static/tested_questions.json "
          f"({sum(len(x['questions']) for x in listed)} questions in the Ask box's list)")


name = sys.argv[1]
m = load_model(); con = open_db(); v, l = discover_values(con, m)
backend = ClaudeBackend(name) if name.startswith("claude") else OllamaBackend(name)
a = Asker(m, v, l, Compiler(m, v, l), backend=backend)
a.ask("unemployment by state")   # warm-up: load the model
passed, times, results = 0, [], []
for group, q, check in CASES:
    t = time.time()
    try:
        out = a.ask(q); good = bool(check(out))
    except AskError as e:
        out, good = {"error": str(e), "spec": None}, False
    times.append(time.time() - t); passed += good
    results.append(dict(group=group, q=q, out=out, **{"pass": good}))
    print(f"{'PASS' if good else 'FAIL'} {times[-1]:4.1f}s  {q}")
    if not good:
        print("      ", json.dumps(out, ensure_ascii=False))
times.sort()
median = times[len(times) // 2]
print(f"\n{name}: {passed}/{len(CASES)} correct; median {median:.1f}s, slowest {times[-1]:.1f}s")
if "--write" in sys.argv[2:]:
    write_outputs(name, results, passed, median, m)

"""Score a local model on plain-English questions, through Ollama. Needs the data (warehouse) and Ollama running.

    .venv/bin/python query_builder/tools/eval_ask.py gemma4:26b

Each question has a check on the spec that comes back (right numbers, categories, filters, calculation).
Re-run after changing the prompt in ask.py or semantic_model.json, or to try another model.
"""
import os, sys, time, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from compiler import Compiler, discover_values, load_model
from server import open_db
from ask import Asker, OllamaBackend, AskError

S = lambda o: o["spec"] or {}
show = lambda o, *m: set(m) <= set(S(o).get("show", []))
by = lambda o, *d: set(d) <= set(S(o).get("by", []))
flt = lambda o, k, *v: set(v) <= set(S(o).get("filters", {}).get(k, []))
calc = lambda o, t: (S(o).get("calc") or {}).get("type") == t
ok = lambda o: o["spec"] is not None and o["problem"] is None

CASES = [
 ("youth unemployment by region, women vs men", lambda o: ok(o) and show(o,"unemployment_rate") and by(o,"region","sex") and flt(o,"age_group","15-29")),
 ("How has women's participation changed since 2017-18?", lambda o: ok(o) and show(o,"lfpr") and calc(o,"change") and flt(o,"sex","Female") and S(o)["calc"].get("from")=="2017-18"),
 ("what share of students go to private schools in each state", lambda o: ok(o) and show(o,"enrolment") and by(o,"state","management") and calc(o,"share")),
 ("class sizes by school level", lambda o: ok(o) and show(o,"pupil_teacher_ratio") and by(o,"school_level")),
 ("top 5 states with the highest unemployment", lambda o: ok(o) and show(o,"unemployment_rate") and by(o,"state") and S(o).get("top")==5 and (S(o).get("sort") or {}).get("dir")=="desc"),
 ("female unemployment over time", lambda o: ok(o) and show(o,"unemployment_rate") and by(o,"year") and flt(o,"sex","Female")),
 ("which states have female labour force participation below 30%", lambda o: ok(o) and show(o,"lfpr") and by(o,"state") and flt(o,"sex","Female") and any(c["op"] in ("<","<=") and c["value"]==30 for c in S(o).get("conditions",[]))),
 ("average wages by state", lambda o: o["spec"] is None),
 ("rural vs urban unemployment in Kerala", lambda o: ok(o) and show(o,"unemployment_rate") and by(o,"sector") and flt(o,"state","Kerala")),
 ("how many teachers are there in government schools in Bihar", lambda o: ok(o) and show(o,"teachers") and flt(o,"state","Bihar") and set(S(o).get("filters",{}).get("management",[])) & {"State Government","Central Government"}),
 ("unemployment among graduates by social group", lambda o: ok(o) and show(o,"unemployment_rate") and by(o,"social_group") and flt(o,"education","Graduate and Above")),
 ("casual labour share for women in the east, by state", lambda o: ok(o) and show(o,"casual_share") and by(o,"state") and flt(o,"sex","Female") and flt(o,"region","East")),
 ("map of pupil teacher ratio", lambda o: ok(o) and show(o,"pupil_teacher_ratio") and (by(o,"state") or by(o,"region")) and o["display"]=="map"),
 ("unemployment and pupil teacher ratio by state", lambda o: ok(o) and show(o,"unemployment_rate","pupil_teacher_ratio") and by(o,"state")),
 ("where did unemployment fall the most between 2011-12 and 2023-24", lambda o: ok(o) and show(o,"unemployment_rate") and calc(o,"change") and S(o)["calc"].get("from")=="2011-12" and (S(o).get("sort") or {}).get("dir")=="asc"),
 ("number of girls schools by state", lambda o: ok(o) and show(o,"schools") and by(o,"state") and flt(o,"school_type","Girls")),
 ("how many unemployed young men are there in UP", lambda o: ok(o) and show(o,"unemployed") and flt(o,"sex","Male") and flt(o,"age_group","15-29") and flt(o,"state","Uttar Pradesh")),
 ("labour force participation by education for SC women in rural areas", lambda o: ok(o) and show(o,"lfpr") and by(o,"education") and flt(o,"social_group","SC") and flt(o,"sex","Female") and flt(o,"sector","Rural")),
 ("worker population ratio by school management", lambda o: o["spec"] is None or o["problem"] is None),   # can't be combined: must not come back broken
 ("states where more than half of workers are self-employed", lambda o: ok(o) and show(o,"self_employed_share") and by(o,"state") and any(c["op"] in (">",">=") and c["value"]==50 for c in S(o).get("conditions",[]))),
 # --- 8 questions written after the prompt was tuned
 ("jobless rate for ST youth in the north east", lambda o: ok(o) and show(o,"unemployment_rate") and flt(o,"social_group","ST") and flt(o,"age_group","15-29") and (flt(o,"region","North East") or by(o,"region"))),
 ("compare men and women's work participation in Tamil Nadu since 2004-05", lambda o: ok(o) and (show(o,"wpr") or show(o,"lfpr")) and by(o,"sex") and flt(o,"state","Tamil Nadu") and (calc(o,"change") or by(o,"year"))),
 ("biggest 10 states by school enrolment", lambda o: ok(o) and show(o,"enrolment") and by(o,"state") and S(o).get("top")==10),
 ("how many schools are there in each region, rural and urban", lambda o: ok(o) and show(o,"schools") and by(o,"region","sector")),
 ("regular salaried jobs share for urban graduates over the years", lambda o: ok(o) and show(o,"regular_share") and by(o,"year") and flt(o,"sector","Urban") and flt(o,"education","Graduate and Above")),
 ("states where the pupil teacher ratio in secondary schools is above 30", lambda o: ok(o) and show(o,"pupil_teacher_ratio") and by(o,"state") and flt(o,"school_level","Secondary") and any(c["value"]==30 for c in S(o).get("conditions",[]))),
 ("what is the crime rate in Delhi", lambda o: o["spec"] is None),
 ("percentage of India's unemployed who live in each state", lambda o: ok(o) and show(o,"unemployed") and by(o,"state") and calc(o,"share")),
]

m = load_model(); con = open_db(); v, l = discover_values(con, m)
a = Asker(m, v, l, Compiler(m, v, l), backend=OllamaBackend(sys.argv[1]))
a.ask("unemployment by state")   # warm-up: load the model
passed, times = 0, []
for q, check in CASES:
    t = time.time()
    try:
        out = a.ask(q); good = bool(check(out))
    except AskError as e:
        out, good = {"error": str(e)}, False
    times.append(time.time() - t); passed += good
    print(f"{'PASS' if good else 'FAIL'} {times[-1]:4.1f}s  {q}")
    if not good:
        print("      ", json.dumps(out, ensure_ascii=False))
times.sort()
print(f"\n{sys.argv[1]}: {passed}/{len(CASES)} correct; median {times[len(times)//2]:.1f}s, slowest {times[-1]:.1f}s")

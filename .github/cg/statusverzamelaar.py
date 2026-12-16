"""ChefGuard statusverzamelaar v2 (VOORSTEL).

Vertrouwensanker: jobbindingen in .chefguard/jobs/*.json op main (alleen via door de eigenaar gemergde PR).
Agentbakens (claude/cg-status/<job>) zijn onbevestigde meldingen; feiten worden hier zelf gecontroleerd.
Per job één issue "[cg-job] <id>"; toestandsregister = markers in commentaar van github-actions[bot].
Voert geen branch-inhoud uit. Leesfouten worden LEESFOUT, nooit STIL.
"""
import json, os, re, subprocess, sys, datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

BOT = "github-actions[bot]"
TERMINAAL = {"KLAAR", "STOP"}
NIET_TERMINAAL = {"WACHT_OP_INVOER", "GEPAUZEERD_FOUT", "BEURT_BEEINDIGD_ZONDER_EINDSTATUS"}
MARK = "<!-- cg-status:"
LEDGER = "<!-- cg-herstel:"
JOB_RE = re.compile(r"[A-Za-z0-9._-]{3,80}")
SHA_RE = re.compile(r"[0-9a-f]{40}")
HEX64 = re.compile(r"[0-9a-f]{64}")


class LeesFout(Exception):
    pass


def sh(*a, inp=None):
    r = subprocess.run(a, capture_output=True, text=True, input=inp)
    if r.returncode:
        raise LeesFout("git/gh command failed")
    return r.stdout


def nu():
    return datetime.datetime.now(datetime.timezone.utc)


def kort(v, n=300):
    return re.sub(r"[`<>@\r]", "", str(v if v is not None else ""))[:n]


# ---------- vertrouwde jobbindingen (main) ----------
def lees_bindingen(map_=".chefguard/jobs"):
    uit, fouten = {}, []
    if not os.path.isdir(map_):
        return uit, fouten
    for naam in sorted(os.listdir(map_)):
        if not naam.endswith(".json"):
            continue
        try:
            b = json.load(open(os.path.join(map_, naam)))
            jid = b["job_id"]
            assert jid == "cg-proef-p1p2-20261216-01" and naam == f"{jid}.json"
            assert HEX64.fullmatch(b["opdracht_sha256"]) and SHA_RE.fullmatch(b["base_sha"])
            assert b["code_branch"] == "claude/proef-p1p2-20261216-01"
            assert b["status_branch"] == f"claude/cg-status/{jid}"
            assert b.get("max_herstel") == 0 and b["opdracht_sha256"] == "f494f3deb54029dccb2bc81ab6e38ad2d485302db1178dd87f9c9002516a78b9"
            b["stil_uren"] = float(b.get("stil_uren", 3))
            b["geregistreerd"] = registratietijd(os.path.join(map_, naam))
            uit[jid] = b
        except Exception as e:
            fouten.append(f"{naam}: binding ongeldig ({type(e).__name__})")
    return uit, fouten


def registratietijd(pad):
    try:
        ts = sh("git", "log", "-1", "--format=%ct", "--", pad).strip()
        return datetime.datetime.fromtimestamp(int(ts), datetime.timezone.utc)
    except Exception:
        return None


# ---------- git: alleen gerichte refs uit bindingen ----------
def remote_tip(ref):
    """None = bestaat niet; LeesFout = kon niet lezen."""
    out = sh("git", "ls-remote", "origin", f"refs/heads/{ref}")
    return out.split()[0] if out.strip() else None


def haal(ref):
    sh("git", "fetch", "--no-tags", "-q", "origin", f"+refs/heads/{ref}:refs/remotes/origin/{ref}")


def lees_baken(b):
    """Geeft (baken|None). LeesFout bij leesproblemen."""
    if remote_tip(b["status_branch"]) is None:
        return None
    haal(b["status_branch"])
    raw = sh("git", "show", f"origin/{b['status_branch']}:status.json")[:200_000]
    try:
        return json.loads(raw)
    except Exception:
        raise LeesFout("status.json is geen geldige JSON")


def toets(baken, b):
    """Toetst een onbevestigde agentmelding tegen de binding en de werkelijke remote-toestand."""
    if not isinstance(baken, dict) or baken.get("schema") != "chefguard-statusbaken/2":
        return {"toestand": "ONGELDIG_BAKEN", "reden": "schema"}
    afwijking = []
    if baken.get("job_id") != b["job_id"]: afwijking.append("job_id")
    if baken.get("opdracht_sha256") != b["opdracht_sha256"]: afwijking.append("opdracht_sha256")
    if baken.get("base_sha") != b["base_sha"]: afwijking.append("base_sha")
    if baken.get("code_branch") != b["code_branch"]: afwijking.append("code_branch")
    gemeld = baken.get("toestand_gemeld")
    if not isinstance(gemeld, str) or gemeld not in TERMINAAL | NIET_TERMINAAL: afwijking.append("toestand")
    if baken.get("herstel_ronde") != 0: afwijking.append("herstel_ronde")
    head = str(baken.get("code_head_lokaal") or "")
    if not SHA_RE.fullmatch(head): afwijking.append("code_head")
    if afwijking:
        return {"toestand": "ONGELDIG_BAKEN", "reden": "afwijkend t.o.v. binding: " + ",".join(afwijking)}
    tip = remote_tip(b["code_branch"])          # LeesFout propageert
    bevestigd = tip == head
    base_ok = False
    if tip:
        haal(b["code_branch"])
        base_ok = subprocess.run(["git", "merge-base", "--is-ancestor", b["base_sha"], head],
                                 capture_output=True).returncode == 0 if bevestigd else False
    return {"toestand": gemeld, "reden": "fictieve proef", "code_head": head,
            "code_head_bevestigd": bevestigd and base_ok, "base_voorouder": base_ok, "remote_tip": tip,
            "ronde": 0, "mandaat_id": "",
            "pr": str(baken.get("pr")) if re.fullmatch(r"[1-9][0-9]{0,8}", str(baken.get("pr"))) else "", "resultaatbestand": ""}


# ---------- pure beslislogica (getest) ----------
def sleutel_van(feit):
    if feit is None:
        return ["GEEN_BAKEN", "", ""]
    return [feit["toestand"], feit.get("code_head", ""), feit.get("reden", ""), feit.get("code_head_bevestigd"), feit.get("base_voorouder")]


def besluit(feit, laatste, nu_, stil_uren, registratie):
    """feit: getoetste toestand, {'toestand':'LEESFOUT'} of None (geen baken).
    laatste: (sleutel, tijd) van het laatste bot-registerbericht of None; tijd = moment waarop de
    verzamelaar die toestand zelf voor het eerst vastlegde (niet de agentklok).
    registratie: committijd van de binding op main. Geeft (actie, sleutel)."""
    if feit is not None and feit["toestand"] == "LEESFOUT":
        return ("leesfout", None)                       # leesfout is nooit bewijs van stilval
    cur = sleutel_van(feit)
    grens = stil_uren * 3600
    if laatste is None:
        if cur[0] == "GEEN_BAKEN":
            if registratie and (nu_ - registratie).total_seconds() > grens:
                return ("melden", ["STIL"] + cur)
            return ("niets", None)
        return ("melden", cur)
    lkey, ltijd = laatste
    if lkey[:1] == ["STIL"]:
        return ("niets", None) if lkey[1:] == cur else ("melden", cur)
    if lkey != cur:
        return ("melden", cur)
    if cur[0] in TERMINAAL | {"ONGELDIG_BAKEN"}:
        return ("niets", None)
    if (nu_ - ltijd).total_seconds() > grens:        # v1-fout hersteld: verouderde niet-terminale status
        return ("melden", ["STIL"] + cur)
    return ("niets", None)


# ---------- GitHub-register (alleen bot-commentaar telt) ----------
def repo():
    return os.environ["GITHUB_REPOSITORY"]


def commentaar(nummer):
    return json.loads(sh("gh", "api", f"repos/{repo()}/issues/{nummer}/comments", "--paginate"))


def register(comments, marker=MARK):
    uit = []
    for c in comments:
        if c.get("user", {}).get("login") != BOT or marker not in c.get("body", ""):
            continue
        try:
            d = json.loads(c["body"].split(marker, 1)[1].split("-->", 1)[0])
            uit.append((d, datetime.datetime.fromisoformat(c["created_at"].replace("Z", "+00:00"))))
        except Exception:
            continue
    return uit


def job_issue(jid):
    data = json.loads(sh("gh", "issue", "list", "--label", "cg-job", "--state", "all", "--limit", "200",
                         "--search", f"\"[cg-job] {jid}\" in:title", "--json", "number,title"))
    for i in data:
        if i["title"] == f"[cg-job] {jid}":
            return i["number"]
    return None


def tekst(jid, sleutel, feit, b):
    t = sleutel[0]
    r = [f"**{jid}: {t}**  (agentmelding = onbevestigd; feiten hieronder door de verzamelaar gecontroleerd)"]
    if feit and feit.get("code_head"):
        r += [f"- code-branch: `{b['code_branch']}`; gemelde code-head `{feit['code_head']}`",
              f"- code-head op remote bevestigd: {'ja' if feit['code_head_bevestigd'] else 'NEE (remote tip ' + str(feit['remote_tip']) + ')'}",
              f"- baseline `{b['base_sha']}` voorouder: {'ja' if feit['base_voorouder'] else 'nee/onbekend'}",
              f"- reden: {feit['reden'] or '-'}; herstelronde: {feit['ronde']}; PR: {feit['pr'] or 'geen'}",
              f"- resultaatbestand: {feit['resultaatbestand'] or '-'}"]
    elif feit:
        r.append(f"- {feit.get('reden', '')}")
    if t == "STIL":
        r.insert(1, f"- laatst vastgestelde toestand: {sleutel[1]}")
        r.append(f"- Geen nieuwe of afrondende status binnen {b['stil_uren']} uur. Sessie handmatig controleren.")
    r.append("\nStatusmelding, geen acceptatie en geen vrijgave.")
    return "\n".join(r) + f"\n{MARK}{json.dumps(sleutel)}-->"


def main():
    stil_default = float(os.environ.get("CG_STIL_UREN", "3"))
    bindingen, fouten = lees_bindingen()
    try:
        sh("git", "ls-remote", "--heads", "origin", "refs/heads/main")
    except LeesFout as e:
        print(f"::error::Globale leesfout, geen waakhondbeslissingen: {e}")
        raise SystemExit(1)
    for f in fouten:
        print(f"::warning::{f}")
    nu_ = nu()
    probleem = False
    for jid, b in bindingen.items():
        try:
            baken = lees_baken(b)
            feit = toets(baken, b) if baken is not None else None
        except LeesFout as e:
            feit = {"toestand": "LEESFOUT", "reden": kort(e, 200)}
        try:
            nummer = job_issue(jid)
            if nummer is None:
                subprocess.run(["gh", "label", "create", "cg-job", "--color", "BFD4F2",
                                "--description", "ChefGuard job (statusverzamelaar)"], capture_output=True)
                nummer = int(sh("gh", "issue", "create", "--title", f"[cg-job] {jid}", "--label", "cg-job",
                                "--body", "Aangemaakt door de statusverzamelaar op basis van de jobbinding op main.")
                             .strip().rsplit("/", 1)[1])
                reg = []
            else:
                reg = register(commentaar(nummer))
        except LeesFout as e:
            print(f"::error::{jid}: GitHub-register niet leesbaar ({e}); geen beslissing")
            probleem = True
            continue
        laatste = (reg[-1][0], reg[-1][1]) if reg else None
        actie, sleutel = besluit(feit, laatste, nu_, b.get("stil_uren", stil_default), b["geregistreerd"])
        if actie == "leesfout":
            print(f"::warning::{jid}: LEESFOUT ({feit['reden']}); stilteklok niet verder beoordeeld")
            probleem = True
            continue
        if actie == "melden":
            sh("gh", "issue", "comment", str(nummer), "--body-file", "-", inp=tekst(jid, sleutel, feit, b))
    if probleem:
        raise SystemExit(1)   # mislukte run → GitHub-melding aan eigenaar



if __name__ == "__main__":
    main()

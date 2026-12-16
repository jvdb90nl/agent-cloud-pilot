#!/usr/bin/env bash
# ChefGuard statusbaken v2 (VOORSTEL, niet in productie). Alleen actief in Claude Cloud.
# Gebruik: cg-statusbaken.sh <hook-event>   (hookinvoer-JSON op stdin)
# v2: publiceert UITSLUITEND op een aparte statusbranch (claude/cg-status/<job_id>) via git-plumbing.
#     Werkboom, index, HEAD en de codebranch worden niet aangeraakt; de statusketen bevat nooit codecommits.
#     De melding is een onbevestigde agentmelding; de vertrouwde verzamelaar toetst haar tegen de jobbinding op main.
set -u
[ "${CLAUDE_CODE_REMOTE:-}" = "true" ] || exit 0
EVENT="${1:-onbekend}"
cat >/dev/null || true
ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || exit 0
cd "$ROOT" || exit 0
BRANCH="$(git rev-parse --abbrev-ref HEAD 2>/dev/null)"
case "$BRANCH" in claude/cg-status/*) exit 0 ;; claude/*) ;; *) exit 0 ;; esac   # nooit buiten claude/-codebranches
[ -f ".chefguard/job.json" ] || exit 0                                          # geen opdrachtbinding → niets publiceren
python3 - "$EVENT" "$BRANCH" <<'PY' || exit 0
import json, sys, subprocess, datetime, re, os, tempfile
event, branch = sys.argv[1], sys.argv[2]
def git(*a, inp=None, check=False):
    r = subprocess.run(["git", *a], capture_output=True, text=True, input=inp, timeout=60)
    if check and r.returncode: raise RuntimeError(r.stderr.strip())
    return r
try: job = json.load(open(".chefguard/job.json"))
except Exception: sys.exit(0)
jid = str(job.get("job_id", ""))
# Public fictional pilot only: no session IDs, free text, ACs or result paths.
if jid != "cg-proef-p1p2-20261216-01" or branch != "claude/proef-p1p2-20261216-01": sys.exit(0)
try: binding = json.load(open(f".chefguard/jobs/{jid}.json"))
except Exception: sys.exit(0)
if (binding.get("job_id") != jid or binding.get("code_branch") != branch
        or binding.get("status_branch") != f"claude/cg-status/{jid}"
        or binding.get("max_herstel") != 0
        or binding.get("opdracht_sha256") != "f494f3deb54029dccb2bc81ab6e38ad2d485302db1178dd87f9c9002516a78b9"
        or any(job.get(k) != binding.get(k) for k in ("base_sha", "opdracht_sha256"))
        or not re.fullmatch(r"[0-9a-f]{40}", str(binding.get("base_sha", "")))
        or event not in ("Stop", "StopFailure", "Notification")): sys.exit(0)
claimed = job.get("toestand", "")
if event == "StopFailure":
    state, reason = "GEPAUZEERD_FOUT", "fictieve proef: fout"
elif event == "Notification":
    state, reason = "WACHT_OP_INVOER", "fictieve proef: wacht"
elif claimed in ("KLAAR", "STOP"):
    state, reason = claimed, "fictieve proef: " + claimed
else:
    state, reason = "BEURT_BEEINDIGD_ZONDER_EINDSTATUS", "Stop-hook zonder KLAAR/STOP in job.json"
head = git("rev-parse", "HEAD").stdout.strip()
ls = git("ls-remote", "origin", f"refs/heads/{branch}")
remote_head = ls.stdout.split()[0] if ls.returncode == 0 and ls.stdout.strip() else None
status = {
  "schema": "chefguard-statusbaken/2", "job_id": jid, "toestand_gemeld": state, "reden": reason,
  "hook_event": event, "code_branch": branch, "base_sha": job.get("base_sha"),
  "opdracht_sha256": job.get("opdracht_sha256"),
  "code_head_lokaal": head, "code_head_remote_volgens_hook": remote_head,
  "ongepubliceerde_lokale_commits": (remote_head != head),
  "herstel_ronde": 0, "pr": str(job.get("pr")) if re.fullmatch(r"[1-9][0-9]{0,8}", str(job.get("pr"))) else None,
  "tijd_utc": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
}
sb = f"claude/cg-status/{jid}"
tipref = f"refs/cg-baken/{jid}"
def publish():
    f = git("fetch", "--no-tags", "-q", "origin", f"+refs/heads/{sb}:{tipref}")
    parent = git("rev-parse", "-q", "--verify", tipref).stdout.strip() if f.returncode == 0 else ""
    if parent:
        old = git("show", f"{parent}:status.json")
        try:
            o = json.loads(old.stdout); n = dict(status); o.pop("tijd_utc", None); n.pop("tijd_utc", None)
            if o == n: return "ongewijzigd"
        except Exception: pass
    blob = git("hash-object", "-w", "--stdin", inp=json.dumps(status, ensure_ascii=False, indent=2) + "\n", check=True).stdout.strip()
    tree = git("mktree", inp=f"100644 blob {blob}\tstatus.json\n", check=True).stdout.strip()
    env = dict(os.environ, GIT_AUTHOR_NAME="ChefGuard statusbaken", GIT_AUTHOR_EMAIL="statusbaken@invalid",
               GIT_COMMITTER_NAME="ChefGuard statusbaken", GIT_COMMITTER_EMAIL="statusbaken@invalid")
    args = ["git", "commit-tree", tree, "-m", f"cg-status: {jid} {state}"] + (["-p", parent] if parent else [])
    c = subprocess.run(args, capture_output=True, text=True, env=env, check=True).stdout.strip()
    p = git("push", "-q", "origin", f"{c}:refs/heads/{sb}")   # geen --force: alleen aanvullen
    return "gepusht" if p.returncode == 0 else "geweigerd"
res = publish()
if res == "geweigerd":            # gelijktijdige schrijver: eenmaal opnieuw op de nieuwe tip
    res = publish()
print(json.dumps({"systemMessage": f"statusbaken {state}: {res} (aparte statusbranch)"}))
PY
exit 0

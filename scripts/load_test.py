"""Load-test client for the HTTP service (local or behind the load balancer).

    python scripts/load_test.py HOST[:PORT] TOKENFILE OUT.json [--set short|long] [--workers 12] [--retries 0]

Question sets (all unique, so every request misses the cache):
  short  72 "What is the capital of X?" questions; an answer is correct if it names the capital
  long   36 open-ended "Explain ... step by step" questions (long answers); no correctness check

Outcomes are reported separately and a rejected request is never counted as a success:
  200 = answered, 503 = rejected by admission control (Retry-After), 504 = load balancer gave up,
  anything else (401, other 5xx, timeouts, resets) is listed under its own name.
With --retries N a client that gets a 503 waits for Retry-After and tries again (up to N more times);
the first attempt of every request is always reported on its own.
The token is read from a file and never printed.
"""
import argparse
import json
import statistics
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

CAPITALS = [
    ("France", "Paris"), ("Germany", "Berlin"), ("Italy", "Rome"), ("Spain", "Madrid"), ("Portugal", "Lisbon"),
    ("Greece", "Athens"), ("Norway", "Oslo"), ("Sweden", "Stockholm"), ("Finland", "Helsinki"),
    ("Denmark", "Copenhagen"), ("Poland", "Warsaw"), ("Austria", "Vienna"), ("Hungary", "Budapest"),
    ("Ireland", "Dublin"), ("Belgium", "Brussels"), ("Switzerland", "Bern"), ("Czech Republic", "Prague"),
    ("Russia", "Moscow"), ("Turkey", "Ankara"), ("Egypt", "Cairo"), ("Morocco", "Rabat"), ("Kenya", "Nairobi"),
    ("Ethiopia", "Addis Ababa"), ("Ghana", "Accra"), ("Japan", "Tokyo"), ("China", "Beijing"),
    ("India", "New Delhi"), ("Thailand", "Bangkok"), ("Vietnam", "Hanoi"), ("Indonesia", "Jakarta"),
    ("Philippines", "Manila"), ("South Korea", "Seoul"), ("Mongolia", "Ulaanbaatar"), ("Nepal", "Kathmandu"),
    ("Pakistan", "Islamabad"), ("Iran", "Tehran"), ("Iraq", "Baghdad"), ("Jordan", "Amman"),
    ("Lebanon", "Beirut"), ("Saudi Arabia", "Riyadh"), ("Canada", "Ottawa"), ("Mexico", "Mexico City"),
    ("Cuba", "Havana"), ("Jamaica", "Kingston"), ("Peru", "Lima"), ("Chile", "Santiago"),
    ("Argentina", "Buenos Aires"), ("Colombia", "Bogota"), ("Venezuela", "Caracas"), ("Brazil", "Brasilia"),
    ("Australia", "Canberra"), ("New Zealand", "Wellington"), ("Iceland", "Reykjavik"), ("Estonia", "Tallinn"),
    ("Latvia", "Riga"), ("Lithuania", "Vilnius"), ("Ukraine", "Kyiv"), ("Romania", "Bucharest"),
    ("Bulgaria", "Sofia"), ("Serbia", "Belgrade"), ("Croatia", "Zagreb"), ("Slovenia", "Ljubljana"),
    ("Algeria", "Algiers"), ("Tunisia", "Tunis"), ("Libya", "Tripoli"), ("Sudan", "Khartoum"),
    ("Angola", "Luanda"), ("Zambia", "Lusaka"), ("Zimbabwe", "Harare"), ("Uganda", "Kampala"),
    ("Senegal", "Dakar"), ("Mali", "Bamako"),
]
TOPICS = [
    "photosynthesis", "the water cycle", "plate tectonics", "how vaccines work", "the French Revolution",
    "how a refrigerator works", "inflation", "the internet", "black holes", "DNA replication",
    "supply and demand", "how airplanes fly", "the Roman Empire", "machine learning", "climate change",
    "the immune system", "how batteries work", "the Industrial Revolution", "quantum computing",
    "the human heart", "cloud computing", "how GPS works", "the theory of evolution", "nuclear power",
    "the stock market", "how the brain stores memory", "renewable energy", "the Cold War",
    "how encryption works", "volcanoes", "the Silk Road", "how microwaves heat food", "blockchain",
    "the solar system", "antibiotic resistance", "how elections work",
]


def build(question_set):
    if question_set == "short":
        return [(f"What is the capital of {c}?", cap) for c, cap in CAPITALS]
    return [(f"Explain in detail, step by step, how {t} works and why it matters.", None) for t in TOPICS]


def norm(text):
    return text.lower().replace("é", "e").replace("á", "a").replace("í", "i")


def one_attempt(url, token, question, timeout):
    request = urllib.request.Request(
        url, data=json.dumps({"question": question}).encode(), headers={"X-Api-Token": token})
    started = time.time()
    status, answer, retry_after, error = None, "", 0, ""
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status, answer = response.status, json.load(response).get("answer", "")
    except urllib.error.HTTPError as exc:
        status = exc.code
        retry_after = int(exc.headers.get("Retry-After") or 0)
    except Exception as exc:  # timeouts, resets
        error = type(exc).__name__
    return status, answer, retry_after, error, round(time.time() - started, 1)


def run_request(job):
    index, (question, expected), url, token, retries, timeout = job
    begun, first = time.time(), None
    for attempt in range(retries + 1):
        status, answer, retry_after, error, seconds = one_attempt(url, token, question, timeout)
        if first is None:
            first = (status or error, seconds)
        if status == 503 and attempt < retries:
            time.sleep(max(retry_after, 1))
            continue
        break
    ok = status == 200
    return {
        "i": index, "first_outcome": str(first[0]), "first_seconds": first[1],
        "final_outcome": str(status or error), "attempts": attempt + 1, "ok_seconds": seconds,
        "total_seconds": round(time.time() - begun, 1), "answer_chars": len(answer),
        "checked": ok and expected is not None,
        "correct": ok and expected is not None and norm(expected) in norm(answer),
    }


def summarise(results, wall):
    def counts(key):
        out = {}
        for r in results:
            out[r[key]] = out.get(r[key], 0) + 1
        return dict(sorted(out.items()))

    ok = [r for r in results if r["final_outcome"] == "200"]
    lat = sorted(r["ok_seconds"] for r in ok)
    checked = [r for r in ok if r["checked"]]
    print(f"requests: {len(results)}   wall: {wall / 60:.1f} min")
    print("first attempt outcomes :", counts("first_outcome"))
    print("final outcomes         :", counts("final_outcome"), "(503 = rejected, 504 = load balancer timeout)")
    print(f"successful (200)       : {len(ok)}   throughput: {len(ok) / (wall / 60):.1f} successful answers/min")
    if lat:
        p90 = lat[max(int(len(lat) * 0.9) - 1, 0)]
        print(f"latency of successes   : min {lat[0]} median {statistics.median(lat)} p90 {p90} max {lat[-1]} s")
    if checked:
        print(f"answer correctness     : {sum(r['correct'] for r in checked)}/{len(checked)} of the successful answers")
    print(f"rejected requests are not counted as successes; attempts used: {sum(r['attempts'] for r in results)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("host")
    parser.add_argument("tokenfile")
    parser.add_argument("out")
    parser.add_argument("--set", choices=["short", "long"], default="short")
    parser.add_argument("--workers", type=int, default=12)
    parser.add_argument("--retries", type=int, default=0)
    parser.add_argument("--timeout", type=int, default=700, help="client timeout per attempt, seconds")
    parser.add_argument("--limit", type=int, default=0, help="use only N questions of the set")
    parser.add_argument("--offset", type=int, default=0, help="start at question number N of the set")
    args = parser.parse_args()
    token = open(args.tokenfile).read().strip()
    url = f"http://{args.host}/ask"
    questions = build(args.set)[args.offset:][: args.limit or None]
    jobs = [(i, q, url, token, args.retries, args.timeout) for i, q in enumerate(questions)]
    started = time.time()
    with ThreadPoolExecutor(args.workers) as pool:
        results = list(pool.map(run_request, jobs))
    with open(args.out, "w") as handle:
        json.dump(results, handle, indent=1)
    summarise(results, time.time() - started)


if __name__ == "__main__":
    main()

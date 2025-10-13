import redis, json, time, requests, fitz, os

API_URL = os.getenv("API_URL", "http://api:3000")
r = redis.Redis(host='redis', port=6379, decode_responses=True)

print("[Worker] 🟢 Started PDF worker, waiting for jobs...")

IGNORED_TITLES = [
    "literaturverzeichnis",
    "anhang",
    "internetlinks",
    "danksagung",
    "bibliographie",
    "references",
    "verzeichnisse",
    "vorwort"
]

while True:
    job = r.blpop("pdf:queue", timeout=5)
    if not job:
        continue

    _, payload = job
    data = json.loads(payload)
    user_id = data["userId"]
    file_path = data["filePath"]

    print(f"[Worker] 📄 Processing PDF for user={user_id}: {file_path}")

    try:
        doc = fitz.open(file_path)
        toc = doc.get_toc(simple=True)

        if toc:
            print("[Worker] ✅ TOC found – using native outline (only Level 1 chapters)")
            chapters = []

            # 🧠 Versuch: Course Title aus erster Seite (großer Text oder Überschrift)
            first_page_text = doc.load_page(0).get_text("text").splitlines()
            possible_title = next(
                (line.strip() for line in first_page_text if len(line.strip()) > 10), None
            )
            course_title = possible_title or "Kurs Title konnte nicht identifizt werden"

            # nur Level 1-Kapitel nehmen
            level1_indices = [i for i, e in enumerate(toc) if e[0] == 1]

            for idx, i in enumerate(level1_indices):
                level, title, page_num = toc[i]
                normalized = title.lower().strip()

                # ❌ Skip ignored entries
                if any(bad in normalized for bad in IGNORED_TITLES):
                    print(f"[Worker] ⏭️ Ignored chapter: {title}")
                    continue

                start_page = max(page_num - 1, 0)
                end_page = (
                    toc[level1_indices[idx + 1]][2] - 1
                    if idx + 1 < len(level1_indices)
                    else len(doc)
                )

                text = "\n".join(
                    doc.load_page(p).get_text("text") for p in range(start_page, end_page)
                )

                chapters.append({
                    "number": str(len(chapters) + 1),
                    "title": title.strip(),
                    "content": text.strip(),
                })
                print(f"[Worker] ✅ Kapitel {len(chapters)}: {title} (Seiten {start_page+1}-{end_page})")

            if not chapters:
                print("[Worker] ⚠️ No valid chapters found after filtering – using AI fallback")

            result = {
                "userId": user_id,
                "courseTitle": course_title,
                "chapters": chapters,
            }
            requests.post(f"{API_URL}/uploads/result", json=result)
            print(f"[Worker] ✅ Sent to /uploads/result")

        # ⚠️ Fall 2: Kein TOC → AI-Fallback
        else:
            print("[Worker] ⚠️ Kein TOC erkannt – sende ersten Seiten an /ai/detect-toc")

            preview_text = "\n".join(
                doc.load_page(p).get_text("text") for p in range(min(6, len(doc)))
            )

            ai_response = requests.post(
                f"{API_URL}/ai/detect-toc",
                json={"userId": user_id, "pdfPreviewText": preview_text},
            )

            ai_data = ai_response.json() or {}
            toc_entries = ai_data.get("toc", [])
            course_title = ai_data.get("courseTitle", "Unbekannter Kurs")

            # ❌ Filter out unwanted TOC items
            toc_entries = [
                entry for entry in toc_entries
                if not any(bad in entry["title"].lower() for bad in IGNORED_TITLES)
            ]

            print(f"[Worker] 🧠 AI returned {len(toc_entries)} valid chapters for '{course_title}'")

            chapters = []
            for idx, entry in enumerate(toc_entries):
                start_page = int(entry.get("page", 1)) - 1
                end_page = (
                    int(toc_entries[idx + 1].get("page", len(doc))) - 1
                    if idx + 1 < len(toc_entries)
                    else len(doc)
                )
                text = "\n".join(
                    doc.load_page(p).get_text("text")
                    for p in range(start_page, min(end_page, len(doc)))
                )
                chapters.append({
                    "number": str(idx + 1),
                    "title": entry["title"].strip(),
                    "content": text.strip(),
                })

            result = {
                "userId": user_id,
                "cleanText": {
                    "courseTitle": course_title,
                    "chapters": chapters,
                },
            }
            requests.post(f"{API_URL}/ai/pdf-post-processing", json=result)
            print(f"[Worker] ✅ Sent to /ai/pdf-post-processing")

        print(f"[Worker] 🏁 Finished job for user={user_id}")

    except Exception as e:
        print(f"[Worker] ❌ Error: {e}")
        time.sleep(2)

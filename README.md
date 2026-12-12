# LogSense — система обробки логів програмного забезпечення

Курсова робота з дисципліни «Алгоритми розв'язування задач в комп'ютерних науках».
Виконав: **Можаровський Ярослав Сергійович**.

LogSense завантажує журнали (логи) програм, автоматично виділяє шаблони подій,
групує події в сесії, шукає записи повнотекстовим пошуком і виявляє аномальну
поведінку системи. Усі алгоритми працюють локально, без зовнішніх сервісів і API-ключів.

| Етап | Алгоритми |
|---|---|
| Розбір заголовка рядка | регулярні вирази з автовизначенням формату (LogSense, HDFS, generic) |
| Виділення шаблонів (log parsing) | **Drain** (дерево фіксованої глибини) vs базовий **Regex**-парсер |
| Ознаки | вектори кількостей подій «сесія × шаблон», послідовності шаблонів |
| Виявлення аномалій | **Rules** (ERROR/FATAL), **PCA** (SPE + Q-статистика), **Isolation Forest**, **марковська модель** переходів |
| Пошук | інвертований індекс + ранжування **Okapi BM25** |
| Оцінювання | Grouping Accuracy, Precision / Recall / F1, ROC AUC, P@10, MRR, NDCG |

## Запуск на macOS

Потрібен Python 3.9+ (перевірити: `python3 --version`; якщо немає — `brew install python`
або `xcode-select --install`).

```bash
cd logsense
./run.sh        # або: bash run.sh
```

Скрипт створить віртуальне середовище `.venv`, встановить залежності й запустить сервер.
Відкрийте у браузері **http://127.0.0.1:8000**. Документація REST API (Swagger): **http://127.0.0.1:8000/docs**.

Те саме вручну:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.api.main:app --reload
```

Зупинити сервер — `Ctrl+C`.

## Запуск на Windows

1. Встановіть Python 3.9+ з https://www.python.org/downloads/ і під час встановлення позначте **Add python.exe to PATH**.
2. Скопіюйте папку `logsense` на локальний диск (не запускайте з флешки).
3. Двічі клацніть `run.bat` (або в терміналі: `run.bat`). Перший запуск потребує інтернету для встановлення бібліотек.
4. Браузер відкриється на **http://127.0.0.1:8000**.

Вручну (PowerShell):

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn app.api.main:app
```

Якщо порт 8000 зайнятий: `python -m uvicorn app.api.main:app --port 8001`.

### Швидка демонстрація у веб-інтерфейсі

1. Ліва панель → «Демо-журнал з розміткою» → **Згенерувати й обробити** (2000 сесій, 6 % аномалій).
2. Вкладки: **Огляд** (графіки), **Аномалії** (клік по групі показує її події), **Шаблони**,
   **Пошук** (напр. `database timeout`), **Журнал** (фільтри), **Оцінювання** (P/R/F1 методів).
3. Власний файл: «Завантажити журнал» → `data/raw/app.log`, еталон — `data/raw/baseline_normal.log`.

### Консольний режим

```bash
python -m app.cli data/raw/app.log --baseline data/raw/baseline_normal.log --labels data/raw/app_labels.csv
```

### Тести та експерименти

```bash
python -m pytest -v                          # 23 модульні та інтеграційні тести
python -m experiments.run_experiments        # усі експерименти (~1 хв), результати в experiments/results/
python -m experiments.run_experiments --quick
python -m app.ingestion.generator --sessions 5000 --anomaly-rate 0.1 --name big   # новий синтетичний журнал
```

### Docker (необов'язково)

```bash
docker build -t logsense .
docker run -p 8000:8000 logsense
```

## Структура проєкту

```
logsense/
├── app/
│   ├── api/            # FastAPI: REST API + веб-інтерфейс (static/)
│   ├── ingestion/      # loader.py — розбір рядків; generator.py — синтетичні журнали з розміткою
│   ├── parsing/        # drain.py — Drain; regex_parser.py — базовий парсер
│   ├── features/       # windowing.py — сесії / часові вікна, матриця подій
│   ├── detection/      # detectors.py — Rules, PCA, Isolation Forest, Markov
│   ├── search/         # bm25.py — інвертований індекс і BM25
│   ├── storage/        # db.py — SQLite
│   ├── pipeline.py     # конвеєр обробки
│   ├── evaluation.py   # метрики
│   ├── cli.py          # консольний інтерфейс
│   └── config.py       # параметри (змінні середовища LOGSENSE_*)
├── data/
│   ├── raw/            # app.log (з аномаліями) + розмітка, baseline_normal.log
│   ├── external/loghub # еталонні набори Loghub-2k
│   └── processed/      # база SQLite
├── experiments/        # run_experiments.py, download_loghub.py, results/
├── tests/
├── config/.env.example
├── Dockerfile, requirements.txt, run.sh
```

## REST API

| Метод | Шлях | Призначення |
|---|---|---|
| GET | `/api/health` | стан сервісу, доступні парсери й детектори |
| POST | `/api/runs/upload` | обробка файлу (`file`, необов'язково `baseline`, `parser`) |
| POST | `/api/runs/demo` | генерація та обробка демо-журналу |
| GET | `/api/runs` | історія запусків |
| GET | `/api/runs/{id}` | зведення: рівні, компоненти, динаміка, шаблони, час етапів |
| GET | `/api/runs/{id}/templates` | шаблони подій |
| GET | `/api/runs/{id}/anomalies?method=` | аномальні групи з поясненнями |
| GET | `/api/runs/{id}/groups/{group}` | події групи (сесії) |
| GET | `/api/runs/{id}/records` | записи журналу з фільтрами |
| GET | `/api/runs/{id}/search?q=` | пошук BM25 |
| GET | `/api/runs/{id}/evaluation` | Precision/Recall/F1 (для розмічених журналів) |
| DELETE | `/api/runs/{id}` | видалення запуску |

## Основні результати експериментів

Повні таблиці — `experiments/results/results.md`.

* **Парсинг:** Drain (depth = 3, st = 0,5) — GA = 1,000 на синтетичних даних проти 0,197 у Regex;
  середня GA на 9 наборах (з Loghub) 0,761 проти 0,692.
* **Аномалії з еталонним журналом:** марковська модель F1 ≈ 0,90, PCA ≈ 0,85, Isolation Forest ≈ 0,25, правила ≈ 0,39.
* **Аномалії без еталону:** найкращий Isolation Forest (F1 ≈ 0,47, AUC ≈ 0,95); марковська модель деградує через «забруднення» навчальних даних.
* **Пошук:** BM25 — P@10 = 0,89 проти 0,48 у grep; затримка ~0,3 мс.
* **Продуктивність:** Drain ≈ 300 тис. рядків/с на одному ядрі.

## Джерела алгоритмів

* He P. et al. Drain: An Online Log Parsing Approach with Fixed Depth Tree. ICWS 2017.
* Xu W. et al. Detecting Large-Scale System Problems by Mining Console Logs. SOSP 2009.
* Liu F. T., Ting K. M., Zhou Z.-H. Isolation Forest. ICDM 2008.
* Du M. et al. DeepLog: Anomaly Detection and Diagnosis from System Logs. CCS 2017.
* Zhu J. et al. Tools and Benchmarks for Automated Log Parsing. ICSE-SEIP 2019.
* Zhu J. et al. Loghub: A Large Collection of System Log Datasets. ISSRE 2023.
* Robertson S., Zaragoza H. The Probabilistic Relevance Framework: BM25 and Beyond. 2009.

Chart.js 4.4.1 (MIT) постачається локально в `app/api/static/`.

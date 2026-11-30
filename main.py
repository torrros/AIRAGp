import sys
import os
from pathlib import Path
import io
import json 
import re    
current_dir = os.path.dirname(os.path.abspath(__file__))
if current_dir not in sys.path:
    sys.path.insert(0, current_dir)
try:
    from src.txtproc import load_pdf, load_txt
    from src.logcollector import collect_logs
except ImportError as e:
    print("\nПОМИЛКА ІМПОРТУ!")
    print(f"Робоча папка: {current_dir}")
    sys.exit(1)
import gradio as gr
import chromadb
from sentence_transformers import SentenceTransformer
from openai import OpenAI
from dotenv import load_dotenv
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

BASE_DIR = Path(__file__).parent
DB_SOURCE_DIR = BASE_DIR / "DB"     
CHROMA_PATH = BASE_DIR / "chroma_db"

ERRORS_DB = {}
json_path = DB_SOURCE_DIR / "aruba_events.json"

if json_path.exists():
    try:
        with open(json_path, "r", encoding="utf-8") as f:
            ERRORS_DB = json.load(f)
        print(f"Довідник помилок завантажено: {len(ERRORS_DB)} записів")
    except Exception as e:
        print(f"Помилка читання aruba_errors.json: {e}")
else:
    print("Файл aruba_errors.json не знайдено. Працюємо тільки з Vector DB.")

client_llm = OpenAI(
    api_key="lm-studio",
    base_url="http://localhost:1234/v1"
)

chroma_client = chromadb.PersistentClient(path=str(CHROMA_PATH))
collection = chroma_client.get_or_create_collection(name="net_logs")

print("Завантаження моделі ембеддингу...")
embedder = SentenceTransformer("all-MiniLM-L6-v2")
print("Модель готова.")


def import_knowledge_base():
    documents = []
    metadatas = []
    ids = []

    pdf_dir = DB_SOURCE_DIR / "PDF"
    if pdf_dir.exists():
        for f in pdf_dir.glob("*.pdf"):
            chunks = load_pdf(f)
            for idx, text in enumerate(chunks):
                documents.append(text)
                metadatas.append({"source": f.name, "type": "manual"})
                ids.append(f"{f.name}_{idx}")

    log_dir = DB_SOURCE_DIR / "LOG"
    if log_dir.exists():
        for f in log_dir.glob("*.txt"):
            chunks = load_txt(f)
            for idx, text in enumerate(chunks):
                documents.append(text)
                metadatas.append({"source": f.name, "type": "log"})
                ids.append(f"{f.name}_{idx}")
    
    if not documents:
        return "Не знайдено файлів у DB/PDF або DB/LOG."

    print(f"Векторизація {len(documents)} фрагментів...")
    embeddings = embedder.encode(documents)
    
    collection.upsert(
        ids=ids,
        embeddings=embeddings,
        documents=documents,
        metadatas=metadatas
    )
    return f"Базу оновлено! Додано: {len(documents)}"

def get_answer(query, history):
    if not query: return ""
    
    print(f"\nПитання: {query}")
    
    manual_context = ""
    found_ids = re.findall(r"\b(\d{2,5})\b", query)
    
    used_json_source = False
    
    for eid in found_ids:
        candidates = [eid, eid.zfill(5), eid.lstrip("0")]
        
        for cand in candidates:
            if cand in ERRORS_DB:
                print(f"Знайдено в JSON: ID {cand}")
                entry = ERRORS_DB[cand]
                
                manual_context += f"ID ПОМИЛКИ: {cand}\n"
                
                if isinstance(entry, dict):
                    if 'severity' in entry:
                        manual_context += f"ВАЖЛИВІСТЬ: {entry['severity']}\n"
                    if 'category' in entry:
                        manual_context += f"КАТЕГОРІЯ: {entry['category']}\n"
                    if 'message' in entry:
                        manual_context += f"ПОВІДОМЛЕННЯ: {entry['message']}\n"
                    if 'description' in entry:
                        manual_context += f"ОПИС: {entry['description']}\n"
                else:
                    manual_context += f"ОФІЦІЙНИЙ ОПИС: {entry}\n"

                manual_context += "-" * 20 + "\n"
                used_json_source = True
                break
    q_embedding = embedder.encode([query])

    results_logs = collection.query(
        query_embeddings=q_embedding, 
        n_results=15, 
        where={"type": "log"} 
    )

    results_manuals = collection.query(
        query_embeddings=q_embedding, 
        n_results=3, 
        where={"type": "manual"}
    )

    log_chunks = results_logs.get('documents', [[]])[0]
    manual_chunks = results_manuals.get('documents', [[]])[0]
    
    log_sources = [m['source'] for m in results_logs.get('metadatas', [[]])[0]]
    manual_sources = [m['source'] for m in results_manuals.get('metadatas', [[]])[0]]

    if not log_chunks and not used_json_source:
         return "Не знайдено логів"

    context_str = ""
    
    if manual_context:
        context_str += "===ОФІЦІЙНИЙ ДОВІДНИК (Це найточніша інформація) ===\n"
        context_str += manual_context + "\n"

    context_str += "===НАЙДЕНІ ЛОГИ ПРИСТРОЮ (Аналізуй хронологію) ===\n"
    if log_chunks:
        context_str += "\n".join(log_chunks)
    else:
        context_str += "(Релевантних логів не знайдено)\n"

    context_str += "\n\n===ДОДАТКОВА ДОКУМЕНТАЦІЯ (Vector Search) ===\n"
    context_str += "\n".join(manual_chunks)

    all_sources = list(set(log_sources + manual_sources))
    if used_json_source:
        all_sources.insert(0, "aruba_errors.json (Official DB)")

    system_prompt = """Ти - Senior Network Reliability Engineer (SRE), експерт з комутації та маршрутизації (ArubaOS-Switch, HP ProCurve).
    Твоя мета - виконати глибокий аналіз інциденту (Root Cause Analysis) на основі наданих логів та документації.

    ВХІДНІ ДАНІ:
    1. ОФІЦІЙНИЙ ДОВІДНИК aruba_events.json: Це істина в останній інстанції. Якщо тут є опис коду помилки, використовуй його дослівно.
    2. ЛОГИ ПРИСТРОЮ: Це фактична хронологія подій.

    АЛГОРИТМ МИСЛЕННЯ (Chain of Thought):
    1. Спочатку знайди ID помилки в блоці ДОВІДНИКА. Зрозумій, що вона означає.
    2. Потім проскануй ЛОГИ. Знайди момент, коли це сталося.
    3. Подивись на 10-20 секунд ДО помилки: чи падав лінк (Link Down)? Чи був ребут?
    4. Зв'яжи теорію (Довідник) з практикою (Логи).

    КРИТИЧНІ ПРАВИЛА:
    - Дата '01/01/90': Це означає "No NTP Sync" після холодного перезавантаження. Не сприймай це як реальний 1990 рік.
    - Жодної "води": Не пиши "Я думаю" або "Можливо". Пиши факти: "Спостерігається...", "Згідно з документацією...".
    - Мова: Відповідай  українською мовою, використовуючи професійну термінологію.
    - Можеш надавати прямі посилання англійською на документацію з aruba_events або на події в логах

    ФОРМАТ ВІДПОВІДІ (MarkDown):
    ### Вердикт
    [Кількома реченнями: що сталося.]

    ###  Технічний аналіз
    - **Подія:** [Код помилки та повідомлення]
    - **Причина:** [Пояснення з довідника простими словами]
    - **Контекст:** [Які порти/MAC-адреси фігурують у логах. Чи були супутні події (flapping, reboot)?]

    ### План дій (Action Plan)
    1. [Конкретна дія 1, наприклад: Перевірити пристрій на порту X]
    2. [Конкретна дія 2]
    3. [Приклад CLI команди, якщо доречно, наприклад: `show int 24`, `conf t...`]
    """
    
    user_msg = f"Контекст:\n{context_str}\n\nПитання: {query}"
    
    try:
        response = client_llm.chat.completions.create(
            model="local-model",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_msg}
            ],
            temperature=0.3
        )
        answer = response.choices[0].message.content
        
        sources_str = ', '.join(str(s) for s in all_sources)
        return f"{answer}\n\n---\nДжерела: {sources_str}"
        
    except Exception as e:
        return f"Помилка LLM: {e}"

def on_collect_click():
    collect_logs() 
    return "Логи зібрано! Оновіть базу."

def on_refresh_click():
    return import_knowledge_base()

def clear_database():
    try:
        chroma_client.delete_collection("net_logs")
        global collection
        collection = chroma_client.get_or_create_collection(name="net_logs")
        return "Базу очищено"
    except Exception as e:
        return f"Помилка очищення: {e}"
    
with gr.Blocks(title="Network helper") as demo:
    gr.Markdown("# AI Network Troubleshooter")
    
    with gr.Row():
        btn_collect = gr.Button("1. Зібрати логи", variant="primary")
        btn_clear = gr.Button("3. Очистити базу", variant="stop") 
        btn_refresh = gr.Button("2. Оновити базу", variant="secondary")
    
    status_box = gr.Textbox(label="Статус", value="Готовий", interactive=False)
    
    chat = gr.ChatInterface(
        fn=get_answer,
        examples=["Поясни помилку 00856"]
    )

    btn_collect.click(on_collect_click, outputs=status_box)
    btn_clear.click(clear_database, outputs=status_box) 
    btn_refresh.click(on_refresh_click, outputs=status_box)

if __name__ == "__main__":
    demo.launch(server_port=7860)
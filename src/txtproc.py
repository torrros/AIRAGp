import fitz  
from pathlib import Path

def chunk_text(text: str, max_words: int = 300, overlap: int = 50):
    
    words = text.split()
    if not words:
        return []
    
    chunks = []
    step = max_words - overlap
    
    if len(words) <= max_words:
        return [" ".join(words)]

    for i in range(0, len(words), step):
        chunk_words = words[i : i + max_words]
        chunk = ' '.join(chunk_words)
        chunks.append(chunk)
        
        if i + max_words >= len(words):
            break
            
    return chunks

def clean_text(text: str) -> str:
    text = text.replace("\n", " ")
    return " ".join(text.split())

def load_pdf(path: Path):
    try:
        doc = fitz.open(path)
        full_text = ""
        for page in doc:
            text_content = str(page.get_text("text", sort=True))
            full_text += text_content + " "
            
        cleaned_text = clean_text(full_text)
        return chunk_text(cleaned_text, max_words=400, overlap=50)
    except Exception as e:
        print(f"Помилка читання PDF {path.name}: {e}")
        return []

def load_txt(path: Path):
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
        return chunk_text(text, max_words=300, overlap=50)
    except Exception as e:
        print(f"Помилка читання TXT {path.name}: {e}")
        return []
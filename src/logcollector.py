import sys
import io
import time
import os
import pandas as pd
import paramiko
from netmiko import ConnectHandler
from datetime import datetime
from pathlib import Path
from dotenv import load_dotenv

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

BASE_DIR = Path(__file__).parent.parent
load_dotenv(BASE_DIR / ".env")

LOG_DIR = BASE_DIR / "DB" / "LOG"
INVENTORY_FILE = BASE_DIR / "DB" / "switches.xlsx"
LOG_DIR.mkdir(parents=True, exist_ok=True)

JUMP_HOST_1 = {
    "hostname": os.getenv("JH1_IP", "").strip(),
    "username": os.getenv("JH1_USER", "").strip(),
    "password": os.getenv("JH1_PASS", "").strip(),
    "port": int(os.getenv("JH1_PORT", 22))
}

JUMP_HOST_2 = {
    "hostname": os.getenv("JH2_IP", "").strip(),
    "username": os.getenv("JH2_USER", "").strip(),
    "password": os.getenv("JH2_PASS", "").strip(),
    "port": int(os.getenv("JH2_PORT", 22))
}

def create_double_tunnel(target_ip, target_port=22):
    """Створює тунель: Local -> JH1 -> JH2 -> Switch"""
    try:
        client1 = paramiko.SSHClient()
        client1.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client1.connect(
            **JUMP_HOST_1, 
            look_for_keys=False, 
            allow_agent=False,  
            timeout=10
        )
        transport1 = client1.get_transport()
        
        if transport1 is None:
            print("Помилка: Немає зв'язку з JH1")
            client1.close()
            return None, None, None
        
        dest_addr = (JUMP_HOST_2["hostname"], JUMP_HOST_2["port"])
        local_addr = ('0.0.0.0', 0)
        channel1 = transport1.open_channel("direct-tcpip", dest_addr, local_addr)
        
        if channel1 is None:
            print("Помилка: Сервер відхилив запит на тунель")
            client1.close()
            return None, None, None

        client2 = paramiko.SSHClient()
        client2.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        client2.connect(
            JUMP_HOST_2["hostname"],
            username=JUMP_HOST_2["username"],
            password=JUMP_HOST_2["password"],
            sock=channel1,      
            look_for_keys=False,
            allow_agent=False,
            banner_timeout=20  
        )
        transport2 = client2.get_transport()

        if transport2 is None:
            print("Помилка: Немає зв'язку з JH2")
            client2.close()
            client1.close()
            return None, None, None
        
        dest_addr_switch = (target_ip, target_port)
        final_channel = transport2.open_channel("direct-tcpip", dest_addr_switch, local_addr)
        
        return final_channel, client1, client2

    except Exception as e:
        print(f"Помилка тунелю: {e}")
        return None, None, None
    
def process_device(device_info):
    ip = device_info['IP']
    print(f"\nПідключення до {ip}")

    sock, client1, client2 = create_double_tunnel(ip)
    
    if not sock:
        print(f"Пропуск {ip}: Не вдалося побудувати тунель.")
        if client2: client2.close()
        if client1: client1.close()
        return

    try:
        net_connect = ConnectHandler(
            device_type=device_info['TYPE'],
            host=ip,
            username=device_info['USER'],
            password=str(device_info['PASS']),
            sock=sock,
            global_delay_factor=2
        )

        net_connect.send_command("no page")
        log_output = net_connect.send_command("show log -r")

        net_connect.disconnect()
      
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        safe_desc = str(device_info.get('description', 'switch')).replace(" ", "_")
        filename = f"{safe_desc}_{ip}_{timestamp}.txt"
        file_path = LOG_DIR / filename
        
        with open(file_path, "w", encoding="utf-8") as f:
            f.write(str(log_output))
        
        print(f"Лог збережено: {filename}")

    except Exception as e:
        print(f"Помилка на свічі {ip}: {e}")
    
    finally:
        if client2: client2.close()
        if client1: client1.close()

def collect_logs():
    print(f"\nЗапуск збору логів: {datetime.now().strftime('%H:%M:%S')} ---")
    
    if not INVENTORY_FILE.exists():
        print(f"switches.xlsx не знайдено: {INVENTORY_FILE}")
        return

    try:
        df = pd.read_excel(INVENTORY_FILE)
        df.columns = df.columns.str.strip()
    except Exception as e:
        print(f"Помилка читання Excel: {e}")
        return

    print(f"Знайдено пристроїв у списку: {len(df)}")

    for index, row in df.iterrows():
        process_device(row)

    print("\n--- Роботу завершено ---")

if __name__ == "__main__":
    collect_logs()
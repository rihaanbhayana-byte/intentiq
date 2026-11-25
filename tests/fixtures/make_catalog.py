"""TEST ONLY: deterministic synthetic catalog with the real catalog.parquet schema (900 products)."""
import json, random
import numpy as np, pandas as pd
CPUS = [("Intel Core i3-1115G4","core_i3"),("Intel Core i5-1135G7","core_i5"),("Intel Core i7-1165G7","core_i7"),
        ("AMD Ryzen 5 5500U","ryzen_5"),("AMD Ryzen 7 5800H","ryzen_7"),("Intel Celeron N4020","celeron_n4020"),("Apple M2","apple_m2")]
LAP = {"HP":["Pavilion 15","Victus 15","Envy x360","Stream 14"],"Lenovo":["IdeaPad 3","Legion 5","ThinkPad E14","Yoga 7"],
       "ASUS":["VivoBook 15","ZenBook 14","TUF Gaming F15"],"Dell":["Inspiron 15","XPS 13"],"Acer":["Aspire 5","Nitro 5","Swift 3"],
       "Apple":["MacBook Air"],"Microsoft":["Surface Laptop 4"],"MSI":["GF63 Thin"],"Samsung":["Galaxy Book2"]}
HPB = {"Sony":["WH-1000XM4","WF-C500","MDR-7506"],"Bose":["QuietComfort 45","QuietComfort Earbuds"],"Soundcore":["Space Q45","Life P3"],
       "JBL":["Tune 760NC","Vibe 200TWS"],"Sennheiser":["HD 280 Pro","Momentum 4"],"Audio-Technica":["ATH-M50x"],"Beats":["Studio Pro","Fit Pro"],
       "Skullcandy":["Hesh ANC","Dime 3"],"TOZO":["T6","NC9"],"Apple":["AirPods Pro"]}


def make(path):
    random.seed(3); np.random.seed(3)
    rows=[]
    for i in range(420):
        b=random.choice(list(LAP)); m=random.choice(LAP[b]); cpu,cpuk=random.choice(CPUS)
        ram=random.choice([4,8,8,16,16,32]); sto=random.choice([64,128,256,512,512,1000]); scr=random.choice([13.3,14.0,15.6,15.6,16.0,17.3])
        gpu=random.choice(["NVIDIA GeForce RTX 3050","Intel Iris Xe","Integrated","AMD Radeon"]) if "Gaming" in m or "Legion" in m or "Nitro" in m or "Victus" in m else random.choice(["Intel Iris Xe","Integrated","Intel UHD"])
        hrs=random.choice([None,8,10,12,15]); wt=round(random.uniform(2.5,5.8),2) if random.random()>.12 else np.nan
        title=f"{b} {m} {scr}\" FHD Laptop, {cpu}, {ram}GB RAM, {sto}GB SSD, {'Windows 11' if b!='Apple' else 'macOS'}"
        feats=[f"Powered by {cpu} for everyday multitasking",f"{ram}GB memory and {sto}GB storage"]+([f"Up to {hrs} hours of battery life"] if hrs else [])+["Backlit keyboard, Wi-Fi 6"]
        rows.append(dict(product_id=f"B0L{i:07d}",category="laptops",title=title,brand=b,price=round(random.uniform(180,1800),2),
            avg_rating=round(random.uniform(3.3,4.9),1),num_ratings=int(random.choice([6,25,90,400,1500,6000])),features=feats,
            description=f"The {b} {m} is a {scr}-inch laptop.",details_json=json.dumps({"Brand":b}),image_url=None,
            ram_gb=float(ram),storage_gb=float(sto),screen_in=scr,weight_lb=wt,processor=cpuk,gpu=gpu,os="Windows 11",
            form_factor=None,connectivity=None,is_wireless=False,has_anc=pd.NA,color="Silver",is_renewed=False,connection=None))
    for i in range(480):
        b=random.choice(list(HPB)); m=random.choice(HPB[b]); ff=random.choice(["over-ear","in-ear","in-ear","on-ear"])
        conn=random.choice(["wireless","wireless","wired","both"]); anc=random.random()<.4
        extra=random.choice(["IPX7 waterproof sweatproof for sports","gaming headset with microphone","deep bass","Hi-Res audio studio monitor","40 hours playtime","ENC mic for clear calls","comfortable memory foam",""])
        title=f"{b} {m} {'Noise Cancelling ' if anc else ''}{'Wireless' if conn!='wired' else 'Wired'} {ff.title()} Headphones, {extra}".strip(", ")
        rows.append(dict(product_id=f"B0H{i:07d}",category="headphones",title=title,brand=b,price=round(random.uniform(12,420),2),
            avg_rating=round(random.uniform(3.3,4.9),1),num_ratings=int(random.choice([5,30,120,800,3159,20000])),features=[extra or "Great sound","Up to 30 hours of playtime"],
            description=f"{b} {m} headphones.",details_json=json.dumps({"Brand":b}),image_url=None,ram_gb=np.nan,storage_gb=np.nan,screen_in=np.nan,
            weight_lb=round(random.uniform(.1,.8),2),processor=None,gpu=None,os=None,form_factor=ff,connectivity=conn,is_wireless=conn!="wired",
            has_anc=anc,color=random.choice(["Black","White","Blue"]),is_renewed=False,connection=conn))
    df=pd.DataFrame(rows)
    for c in ["is_wireless","has_anc"]: df[c]=df[c].astype("boolean")
    df["search_text"]=df["title"]+". "+df["features"].apply(lambda f:" ".join(f))
    df.to_parquet(path, index=False)
    return df

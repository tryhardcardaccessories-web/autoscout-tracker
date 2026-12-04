from datetime import datetime
import io
import json
import os
import re
import urllib.parse
from zoneinfo import ZoneInfo
from bs4 import BeautifulSoup
from google.oauth2 import service_account
import gspread
import pandas as pd
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import (from datetime import datetime
import io
import json
import os
import re
import urllib.parse
from zoneinfo import ZoneInfo
from bs4 import BeautifulSoup
from google.oauth2 import service_account
import gspread
import pandas as pd
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import (
    HRFlowable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
import requests
import streamlit as st

st.set_page_config(
    page_title="Tracker Vendeurs Belges", page_icon="🚗", layout="wide"
)

SHEET_ID = "1uMm1bqAnVb7Qro8biw7xX6NT4QdURD5ILOQy3CwGy_4"

COLUMNS_SCHEMA = [
    "ID",
    "Titre",
    "Année",
    "KM",
    "Prix",
    "Ville",
    "Téléphone",
    "Email",
    "Lien",
    "Vignette",
    "Page",
    "Statut",
    "Conseiller",
    "Dernière action",
    "Commentaires",
]


@st.cache_resource
def get_google_sheet():
  try:
    if hasattr(st, "secrets") and "gcp_service_account" in st.secrets:
      creds_dict = dict(st.secrets["gcp_service_account"])
    else:
      json_path = ".streamlit/secret.json"
      with open(json_path, "r", encoding="utf-8") as f:
        creds_dict = json.load(f)

    if "private_key" in creds_dict:
      pk = str(creds_dict["private_key"])
      pk = pk.replace("\\n", "\n").replace("\\\\n", "\n")
      if "-----BEGIN PRIVATE KEY-----" in pk and "\n" not in pk:
        pk = pk.replace(
            "-----BEGIN PRIVATE KEY-----", "-----BEGIN PRIVATE KEY-----\n"
        ).replace("-----END PRIVATE KEY-----", "\n-----END PRIVATE KEY-----")
      creds_dict["private_key"] = pk

    creds = service_account.Credentials.from_service_account_info(
        creds_dict,
        scopes=[
            "https://www.googleapis.com/auth/spreadsheets",
            "https://www.googleapis.com/auth/drive",
        ],
    )
    gc = gspread.authorize(creds)
    sh = gc.open_by_key(SHEET_ID)
    return sh.get_worksheet(0)
  except Exception as e:
    st.error(f"Erreur de connexion Google Sheets : {e}")
    return None


st.title("🚗 Tracker Vendeurs Belges - Particuliers")
st.markdown(
    "**Sources :** AutoScout24 (Scraping auto + URL) & 2ememain.be (Import"
    " URL) | **Zone :** Frontière Belge (Roncq)"
)

BASE_URL = "https://www.autoscout24.be/fr/lst?fregfrom=2005&custtype=P&cy=B&damaged_listing=exclude&desc=1&kmto=200000&pe_category=1%2C2%2C3&powertype=kw&sort=age&ustate=N%2CU&zipr=20&atype=C&zip=59223&lat=50.7536&lon=3.12028"


def clean_text_key(text):
  """Nettoie une chaîne pour en faire une clé de fusion ultra-robuste."""
  if not text:
    return ""
  return re.sub(r"[^a-z0-9]", "", str(text).lower())


def parse_int_safe(val):
  """Extrait un entier depuis une chaîne (prix, km, année) ou retourne None."""
  if val is None:
    return None
  digits = re.sub(r"[^\d]", "", str(val))
  return int(digits) if digits else None


def find_similar_leads(full_df, target_row, max_results=6):
  """Détecte les fiches similaires déjà référencées dans la base pour la fiche consultée."""
  target_id = int(target_row["ID"])
  t_title_key = clean_text_key(target_row.get("Titre", ""))
  t_words = set(
      re.findall(r"[a-z0-9]{2,}", str(target_row.get("Titre", "")).lower())
  )
  t_year = str(target_row.get("Année", "")).strip()
  t_km = parse_int_safe(target_row.get("KM"))
  t_tel = re.sub(r"[^\d]", "", str(target_row.get("Téléphone", "")))
  t_email = str(target_row.get("Email", "")).strip().lower()
  t_link = str(target_row.get("Lien", "")).strip().split("?")[0].rstrip("/")

  candidates = []

  for _, row in full_df.iterrows():
    cid = int(row["ID"])
    if cid == target_id:
      continue

    score = 0
    reasons = []

    c_link = str(row.get("Lien", "")).strip().split("?")[0].rstrip("/")
    if t_link and c_link and t_link == c_link:
      score += 100
      reasons.append("Même lien")

    c_tel = re.sub(r"[^\d]", "", str(row.get("Téléphone", "")))
    if len(t_tel) >= 8 and c_tel and t_tel[-8:] == c_tel[-8:]:
      score += 80
      reasons.append("Même tél")

    c_email = str(row.get("Email", "")).strip().lower()
    if t_email and "@" in t_email and t_email == c_email:
      score += 80
      reasons.append("Même email")

    c_title_key = clean_text_key(row.get("Titre", ""))
    c_words = set(
        re.findall(r"[a-z0-9]{2,}", str(row.get("Titre", "")).lower())
    )
    c_year = str(row.get("Année", "")).strip()
    c_km = parse_int_safe(row.get("KM"))

    same_year = (
        t_year not in ["", "N/C", "nan"]
        and c_year not in ["", "N/C", "nan"]
        and t_year == c_year
    )
    close_km = (
        t_km is not None and c_km is not None and abs(t_km - c_km) <= 5000
    )

    if t_title_key and c_title_key and t_title_key == c_title_key:
      score += 45
      reasons.append("Titre identique")
    elif t_words and c_words:
      common = t_words.intersection(c_words)
      ratio = len(common) / max(1, min(len(t_words), len(c_words)))
      if len(common) >= 2 and ratio >= 0.6:
        score += 30
        reasons.append("Modèle proche")

    if same_year and score >= 30:
      score += 20
      reasons.append(f"Année {c_year}")

    if close_km and score >= 30:
      score += 20
      reasons.append("KM proche")

    if score >= 50:
      candidates.append({
          "ID": cid,
          "Titre": row.get("Titre", ""),
          "Année": row.get("Année", ""),
          "KM": row.get("KM", ""),
          "Prix": row.get("Prix", ""),
          "Conseiller": str(row.get("Conseiller", "")).strip(),
          "Statut": str(row.get("Statut", "")).strip(),
          "Score": score,
          "Motif": " • ".join(dict.fromkeys(reasons)),
      })

  candidates.sort(key=lambda x: (-x["Score"], -x["ID"]))
  return candidates[:max_results]


def extract_thumbnail_from_soup(soup):
  """Extrait l'URL de la vignette principale depuis og:image ou JSON-LD."""
  og_img = soup.find("meta", property="og:image")
  if og_img and og_img.get("content"):
    img_url = str(og_img["content"]).strip()
    if img_url.startswith("http"):
      return img_url

  for script in soup.find_all("script", type="application/ld+json"):
    try:
      raw_json = script.string
      if not raw_json:
        continue
      ld_data = json.loads(raw_json)
      items = ld_data if isinstance(ld_data, list) else [ld_data]
      for item in items:
        if not isinstance(item, dict):
          continue
        img_field = item.get("image")
        if isinstance(img_field, str) and img_field.startswith("http"):
          return img_field
        if isinstance(img_field, list) and img_field:
          first_img = img_field[0]
          if isinstance(first_img, str) and first_img.startswith("http"):
            return first_img
          if isinstance(first_img, dict) and str(
              first_img.get("url", "")
          ).startswith("http"):
            return str(first_img["url"])
    except Exception:
      continue

  return ""


def parse_single_autoscout_url(url):
  """Scrape une page d'annonce AutoScout24 unitaire via JSON-LD, HTML et vignette."""
  headers = {
      "User-Agent": (
          "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML,"
          " like Gecko) Chrome/122.0.0.0 Safari/537.36"
      ),
      "Accept-Language": "fr-FR,fr;q=0.9,nl;q=0.8",
  }
  clean_url = url.strip().split("?")[0]
  response = requests.get(clean_url, headers=headers, timeout=15)
  if response.status_code != 200:
    raise ValueError(
        f"Impossible d'accéder à l'annonce AutoScout24 (Code HTTP"
        f" {response.status_code})."
    )

  soup = BeautifulSoup(response.text, "html.parser")

  titre = ""
  annee = "N/C"
  km = "N/C"
  prix = "N/C"
  ville = "Belgique (AutoScout24)"
  vignette = extract_thumbnail_from_soup(soup)

  for script in soup.find_all("script", type="application/ld+json"):
    try:
      raw_json = script.string
      if not raw_json:
        continue
      ld_data = json.loads(raw_json)
      items = ld_data if isinstance(ld_data, list) else [ld_data]
      for item in items:
        if not isinstance(item, dict):
          continue
        item_type = str(item.get("@type", ""))
        if any(t in item_type for t in ["Car", "Vehicle", "Product"]):
          if item.get("name"):
            titre = str(item["name"]).strip()

          offers = item.get("offers", {})
          if isinstance(offers, list) and offers:
            offers = offers[0]
          if isinstance(offers, dict) and offers.get("price"):
            p_clean = re.sub(r"[^\d]", "", str(offers["price"]))
            if p_clean:
              prix = p_clean

          mileage = item.get("mileageFromOdometer", {})
          if isinstance(mileage, dict) and mileage.get("value"):
            km_clean = re.sub(r"[^\d]", "", str(mileage["value"]))
            if km_clean:
              km = km_clean
          elif mileage:
            km_clean = re.sub(r"[^\d]", "", str(mileage))
            if km_clean:
              km = km_clean

          reg_date = (
              item.get("dateVehicleFirstRegistered")
              or item.get("vehicleModelDate")
              or item.get("productionDate")
          )
          if reg_date:
            match_y = re.search(r"(19|20)\d{2}", str(reg_date))
            if match_y:
              annee = match_y.group(0)

          seller = (
              offers.get("seller", {}) if isinstance(offers, dict) else {}
          )
          address = (
              seller.get("address", {}) if isinstance(seller, dict) else {}
          )
          if isinstance(address, dict):
            loc = address.get("addressLocality", "")
            postal = address.get("postalCode", "")
            if loc or postal:
              ville = f"{postal} {loc}".strip()
    except Exception:
      continue

  if not titre:
    h1 = soup.find("h1")
    if h1:
      titre = " ".join(h1.get_text(" ", strip=True).split())
    elif soup.title:
      titre = soup.title.text.split("|")[0].split("-")[0].strip()

  page_text = soup.get_text(" | ")

  if prix == "N/C":
    match_p = re.search(r"€\s*([\d\.\s]{3,10})|([\d\.\s]{3,10})\s*€", page_text)
    if match_p:
      raw_p = match_p.group(1) or match_p.group(2)
      cleaned_p = re.sub(r"[^\d]", "", raw_p)
      if cleaned_p:
        prix = cleaned_p

  if km == "N/C":
    match_km = re.search(r"([\d\.\s]{1,9})\s*km\b", page_text, re.IGNORECASE)
    if match_km:
      cleaned_km = re.sub(r"[^\d]", "", match_km.group(1))
      if cleaned_km:
        km = cleaned_km

  if annee == "N/C":
    match_an = re.search(r"\b\d{2}/((?:19|20)\d{2})\b", page_text)
    if match_an:
      annee = match_an.group(1)

  if not titre:
    titre = "Véhicule AutoScout (Import URL)"

  return {
      "Titre": titre,
      "Année": annee,
      "KM": km,
      "Prix": prix,
      "Ville": ville,
      "Téléphone": "Voir sur l'annonce",
      "Email": "",
      "Lien": clean_url,
      "Vignette": vignette,
      "Page": 0,
      "_avertissement": "",
  }


def titre_depuis_slug_2ememain(url):
  """Extrait un titre lisible depuis l'URL 2ememain si le HTML est bloqué."""
  try:
    path = urllib.parse.urlparse(url).path
    derniers_segments = [p for p in path.split("/") if p]
    if not derniers_segments:
      return "Véhicule 2ememain (Import URL)"
    slug = derniers_segments[-1]
    slug_sans_annee = re.sub(r"-(19|20)\d{2}$", "", slug)
    mots = [m for m in slug_sans_annee.split("-") if m]
    return " ".join(mots).title() if mots else "Véhicule 2ememain (Import URL)"
  except Exception:
    return "Véhicule 2ememain (Import URL)"


def parse_single_2ememain_url(url):
  """Tente d'extraire les infos d'une annonce 2ememain.be avec repli propre en cas de blocage."""
  headers = {
      "User-Agent": (
          "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML,"
          " like Gecko) Chrome/124.0.0.0 Safari/537.36"
      ),
      "Accept": (
          "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8"
      ),
      "Accept-Language": "fr-BE,fr;q=0.9,nl-BE;q=0.8,nl;q=0.7",
      "Upgrade-Insecure-Requests": "1",
  }
  clean_url = url.strip().split("?")[0]
  titre = titre_depuis_slug_2ememain(clean_url)
  annee = "N/C"
  km = "N/C"
  prix = "N/C"
  ville = "Belgique (2ememain)"
  vignette = ""
  avertissement = ""

  match_slug_annee = re.search(r"-(19|20)\d{2}(?:/|$)", clean_url)
  if match_slug_annee:
    annee = match_slug_annee.group(1)

  try:
    response = requests.get(clean_url, headers=headers, timeout=12)
    if response.status_code != 200:
      avertissement = (
          f"2ememain a limité la lecture automatique (HTTP {response.status_code})."
          " Fiche créée avec les infos de l'URL : complète le prix et le km."
      )
    else:
      soup = BeautifulSoup(response.text, "html.parser")
      vignette = extract_thumbnail_from_soup(soup)

      h1 = soup.find("h1")
      if h1:
        h1_txt = " ".join(h1.get_text(" ", strip=True).split())
        if h1_txt and "access denied" not in h1_txt.lower():
          titre = h1_txt

      page_text = soup.get_text(" | ")

      match_p = re.search(r"€\s*([\d\.\s]{3,10})|([\d\.\s]{3,10})\s*€", page_text)
      if match_p:
        cleaned_p = re.sub(r"[^\d]", "", match_p.group(1) or match_p.group(2))
        if cleaned_p:
          prix = cleaned_p

      match_an = re.search(
          r"(?:Année de fabrication|Bouwjaar|Année)\s*\|\s*((?:19|20)\d{2})",
          page_text,
          re.IGNORECASE,
      )
      if match_an:
        annee = match_an.group(1)

      match_km = re.search(
          r"(?:Kilométrage|Kilometerstand)\s*\|\s*([\d\.\s]{1,9})\s*km",
          page_text,
          re.IGNORECASE,
      )
      if not match_km:
        match_km = re.search(r"\b([\d\.]{4,9})\s*km\b", page_text, re.IGNORECASE)
      if match_km:
        cleaned_km = re.sub(r"[^\d]", "", match_km.group(1))
        if cleaned_km:
          km = cleaned_km

      match_ville = re.search(
          r"\|\s*([A-ZÀ-Ÿa-zà-ÿ\-\s]{2,30})\s*·\s*\d+\s*km", page_text
      )
      if match_ville:
        ville_candidate = match_ville.group(1).strip()
        if ville_candidate:
          ville = f"{ville_candidate} (2ememain)"

      if prix == "N/C" and km == "N/C":
        avertissement = (
            "Page 2ememain chargée sans détail prix/km lisible : fiche créée,"
            " tu peux saisir le prix et le km directement."
        )
  except Exception:
    avertissement = (
        "Délai ou blocage réseau sur 2ememain : fiche créée avec les infos de"
        " l'URL à compléter."
    )

  return {
      "Titre": titre,
      "Année": annee,
      "KM": km,
      "Prix": prix,
      "Ville": ville,
      "Téléphone": "Voir sur l'annonce",
      "Email": "",
      "Lien": clean_url,
      "Vignette": vignette,
      "Page": 0,
      "_avertissement": avertissement,
  }


def add_single_url_to_sheet(worksheet, url_input):
  """Détecte la source (AutoScout24 ou 2ememain), extrait l'annonce et l'ajoute dans Google Sheets."""
  url_lower = url_input.lower()
  if "autoscout24" in url_lower:
    scraped_item = parse_single_autoscout_url(url_input)
  elif "2ememain.be" in url_lower or "2dehands.be" in url_lower:
    scraped_item = parse_single_2ememain_url(url_input)
  else:
    raise ValueError(
        "URL non reconnue. Veuillez coller un lien provenant d'AutoScout24 ou"
        " de 2ememain.be."
    )

  avertissement = scraped_item.pop("_avertissement", "")

  try:
    data = worksheet.get_all_records()
  except Exception:
    data = []

  db_df = pd.DataFrame(data) if data else pd.DataFrame(columns=COLUMNS_SCHEMA)
  for col in COLUMNS_SCHEMA:
    if col not in db_df.columns:
      db_df[col] = ""

  new_key = (
      f"{clean_text_key(scraped_item['Titre'])}_{scraped_item['Année']}_{scraped_item['KM']}"
  )
  clean_target_link = scraped_item["Lien"].rstrip("/")

  if not db_df.empty:
    db_df["ID"] = (
        pd.to_numeric(db_df["ID"], errors="coerce").fillna(0).astype(int)
    )
    for idx, row in db_df.iterrows():
      existing_link = str(row.get("Lien", "")).strip().split("?")[0].rstrip("/")
      existing_key = (
          f"{clean_text_key(row.get('Titre', ''))}_"
          f"{str(row.get('Année', '')).strip()}_"
          f"{str(row.get('KM', '')).strip()}"
      )
      if (existing_link and existing_link == clean_target_link) or (
          new_key and existing_key == new_key
      ):
        if scraped_item["Prix"] not in ["", "N/C"]:
          db_df.at[idx, "Prix"] = scraped_item["Prix"]
        db_df.at[idx, "Lien"] = scraped_item["Lien"]
        if scraped_item.get("Vignette"):
          db_df.at[idx, "Vignette"] = scraped_item["Vignette"]
        db_df = db_df[COLUMNS_SCHEMA]
        worksheet.clear()
        worksheet.update(
            [db_df.columns.values.tolist()] + db_df.fillna("").values.tolist()
        )
        return int(row["ID"]), False, avertissement

  max_id = int(db_df["ID"].max()) if not db_df.empty else 0
  new_id = max_id + 1

  new_row = {
      "ID": new_id,
      "Titre": scraped_item["Titre"],
      "Année": scraped_item["Année"],
      "KM": scraped_item["KM"],
      "Prix": scraped_item["Prix"],
      "Ville": scraped_item["Ville"],
      "Téléphone": scraped_item["Téléphone"],
      "Email": "",
      "Lien": scraped_item["Lien"],
      "Vignette": scraped_item.get("Vignette", ""),
      "Page": 0,
      "Statut": "",
      "Conseiller": "",
      "Dernière action": "",
      "Commentaires": "",
  }

  db_df = pd.concat([pd.DataFrame([new_row]), db_df], ignore_index=True)
  db_df = (
      db_df[COLUMNS_SCHEMA]
      .sort_values(by="ID", ascending=False)
      .reset_index(drop=True)
  )

  worksheet.clear()
  worksheet.update(
      [db_df.columns.values.tolist()] + db_df.fillna("").values.tolist()
  )
  return new_id, True, avertissement


def merge_selected_leads(worksheet, full_df, selected_ids):
  """Fusionne manuellement plusieurs fiches en conservant la plus récente pour les données véhicule."""
  if len(selected_ids) < 2:
    raise ValueError("Sélectionnez au moins 2 fiches à fusionner.")

  df_work = full_df.copy()
  df_work["ID_Int"] = (
      pd.to_numeric(df_work["ID"], errors="coerce").fillna(0).astype(int)
  )

  subset = df_work[df_work["ID_Int"].isin(selected_ids)].copy()
  if len(subset) < 2:
    raise ValueError("Impossible de retrouver les fiches sélectionnées.")

  subset_sorted = subset.sort_values(by="ID_Int", ascending=False)
  primary = subset_sorted.iloc[0].to_dict()
  others = subset_sorted.iloc[1:]

  comments_list = []
  for _, r in subset_sorted.iterrows():
    c_txt = str(r.get("Commentaires", "")).strip()
    if c_txt and c_txt not in comments_list:
      comments_list.append(c_txt)
  merged_comment = "\n---\n".join(comments_list)

  conseiller_final = str(primary.get("Conseiller", "")).strip()
  if not conseiller_final:
    for _, r in others.iterrows():
      c_val = str(r.get("Conseiller", "")).strip()
      if c_val:
        conseiller_final = c_val
        break

  statut_final = str(primary.get("Statut", "")).strip()
  if not statut_final:
    for _, r in others.iterrows():
      s_val = str(r.get("Statut", "")).strip()
      if s_val:
        statut_final = s_val
        break

  tel_final = str(primary.get("Téléphone", "")).strip()
  if tel_final in ["", "+32", "+32 ", "Voir sur l'annonce"]:
    for _, r in others.iterrows():
      t_val = str(r.get("Téléphone", "")).strip()
      if t_val and t_val not in ["", "+32", "+32 ", "Voir sur l'annonce"]:
        tel_final = t_val
        break

  email_final = str(primary.get("Email", "")).strip()
  if not email_final:
    for _, r in others.iterrows():
      e_val = str(r.get("Email", "")).strip()
      if e_val:
        email_final = e_val
        break

  vignette_final = str(primary.get("Vignette", "")).strip()
  if not vignette_final:
    for _, r in others.iterrows():
      v_val = str(r.get("Vignette", "")).strip()
      if v_val:
        vignette_final = v_val
        break

  date_heure_actuelle = datetime.now(ZoneInfo("Europe/Paris")).strftime(
      "%d/%m/%Y à %H:%M"
  )
  fusion_note = (
      f"Fusion manuelle le {date_heure_actuelle} avec fiche(s)"
      f" #{', #'.join(str(x) for x in others['ID_Int'].tolist())}."
  )
  if merged_comment:
    merged_comment = f"{merged_comment}\n[{fusion_note}]"
  else:
    merged_comment = f"[{fusion_note}]"

  target_id = int(primary["ID_Int"])
  mask_target = df_work["ID_Int"] == target_id
  df_work.loc[mask_target, "Conseiller"] = conseiller_final
  df_work.loc[mask_target, "Statut"] = statut_final
  df_work.loc[mask_target, "Téléphone"] = tel_final
  df_work.loc[mask_target, "Email"] = email_final
  df_work.loc[mask_target, "Vignette"] = vignette_final
  df_work.loc[mask_target, "Commentaires"] = merged_comment
  df_work.loc[mask_target, "Dernière action"] = date_heure_actuelle

  ids_to_remove = [int(x) for x in others["ID_Int"].tolist()]
  df_final = df_work[~df_work["ID_Int"].isin(ids_to_remove)].copy()

  for col in COLUMNS_SCHEMA:
    if col not in df_final.columns:
      df_final[col] = ""

  df_final = df_final[COLUMNS_SCHEMA].sort_values(
      by="ID", ascending=False
  ).reset_index(drop=True)

  worksheet.clear()
  worksheet.update(
      [df_final.columns.values.tolist()] + df_final.fillna("").values.tolist()
  )
  return target_id, ids_to_remove


def run_scraper_integrated(worksheet, max_pages=40):
  headers = {
      "User-Agent": (
          "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML,"
          " like Gecko) Chrome/122.0.0.0 Safari/537.36"
      ),
      "Accept-Language": "fr-FR,fr;q=0.9",
  }

  try:
    data = worksheet.get_all_records()
  except Exception:
    data = []

  db_df = pd.DataFrame(data) if data else pd.DataFrame(columns=COLUMNS_SCHEMA)

  scraped_items = []
  progres_bar = st.progress(0)
  status_text = st.empty()

  for page in range(1, max_pages + 1):
    status_text.text(f"Scraping AutoScout24 - Page {page} sur {max_pages}...")
    progres_bar.progress(page / max_pages)
    page_url = f"{BASE_URL}&page={page}"
    try:
      response = requests.get(page_url, headers=headers, timeout=10)
      if response.status_code != 200:
        continue
      soup = BeautifulSoup(response.text, "html.parser")
      articles = soup.find_all("article")
      if not articles:
        continue

      for article in articles:
        title_elem = article.find("h2")
        titre = title_elem.text.strip() if title_elem else "Vehicule"

        lien = ""
        for a_tag in article.find_all("a", href=True):
          href = a_tag["href"]
          if (
              "-" in href
              or "/offres/" in href
              or "/offers/" in href
              or "/nr/" in href
          ):
            if not href.startswith("javascript"):
              lien = href
              break

        if lien:
          if lien.startswith("/"):
            lien = f"https://www.autoscout24.be{lien}"
          elif not lien.startswith("http"):
            lien = f"https://www.autoscout24.be/{lien}"

        vignette_art = ""
        img_elem = article.find("img", src=True)
        if img_elem and str(img_elem["src"]).startswith("http"):
          vignette_art = str(img_elem["src"]).strip()

        full_text = article.get_text(separator=" | ")
        prix = "N/C"
        for part in full_text.split("|"):
          part_clean = part.strip()
          if "€" in part_clean and len(part_clean) < 15:
            cleaned_p = re.sub(r"[^\d]", "", part_clean)
            if cleaned_p:
              prix = cleaned_p
            break

        km = "N/C"
        for part in full_text.split("|"):
          part_clean = part.strip()
          if (
              "km" in part_clean
              and ("/" not in part_clean)
              and len(part_clean) < 12
          ):
            cleaned_km = re.sub(r"[^\d]", "", part_clean)
            if cleaned_km:
              km = cleaned_km
            break

        annee = "N/C"
        for part in full_text.split("|"):
          part_clean = part.strip()
          if ("/" in part_clean and len(part_clean) <= 7) or (
              part_clean.isdigit()
              and len(part_clean) == 4
              and part_clean.startswith("20")
          ):
            annee = part_clean.split("/")[-1]
            break

        if titre != "Vehicule":
          scraped_items.append({
              "Titre": titre,
              "Année": annee,
              "KM": km,
              "Prix": prix,
              "Ville": "Belgique (Zone frontalière)",
              "Téléphone": "Voir sur l'annonce",
              "Lien": lien,
              "Vignette": vignette_art,
              "Page": page,
          })
    except Exception:
      continue

  status_text.text("Fusion intelligente anti-doublons...")
  scraped_df = pd.DataFrame(scraped_items)

  if not db_df.empty:
    db_df["Key"] = (
        db_df["Titre"].apply(clean_text_key)
        + "_"
        + db_df["Année"].astype(str).str.strip()
        + "_"
        + db_df["KM"].astype(str).str.strip()
    )
  else:
    db_df = pd.DataFrame(columns=COLUMNS_SCHEMA + ["Key"])

  if not scraped_df.empty:
    scraped_df["Key"] = (
        scraped_df["Titre"].apply(clean_text_key)
        + "_"
        + scraped_df["Année"].astype(str).str.strip()
        + "_"
        + scraped_df["KM"].astype(str).str.strip()
    )

  consolidated_rows = {}

  if not db_df.empty:
    for _, row in db_df.iterrows():
      key = row["Key"]
      consolidated_rows[key] = row.to_dict()

  if not scraped_df.empty:
    for _, row in scraped_df.iterrows():
      key = row["Key"]
      scraped_dict = row.to_dict()

      if key in consolidated_rows:
        existing = consolidated_rows[key]
        existing["Page"] = scraped_dict["Page"]
        if str(scraped_dict.get("Prix", "")) not in ["", "N/C"]:
          existing["Prix"] = scraped_dict["Prix"]
        if str(scraped_dict.get("Lien", "")).startswith("http"):
          existing["Lien"] = scraped_dict["Lien"]
        if str(scraped_dict.get("Vignette", "")).startswith("http"):
          existing["Vignette"] = scraped_dict["Vignette"]
      else:
        consolidated_rows[key] = {
            "ID": 0,
            "Titre": scraped_dict["Titre"],
            "Année": scraped_dict["Année"],
            "KM": scraped_dict["KM"],
            "Prix": scraped_dict["Prix"],
            "Ville": scraped_dict["Ville"],
            "Téléphone": scraped_dict["Téléphone"],
            "Email": "",
            "Lien": scraped_dict["Lien"],
            "Vignette": scraped_dict.get("Vignette", ""),
            "Page": int(scraped_dict["Page"]),
            "Statut": "",
            "Conseiller": "",
            "Dernière action": "",
            "Commentaires": "",
            "Key": key,
        }

  db_consolidated_df = pd.DataFrame(list(consolidated_rows.values()))

  if not db_consolidated_df.empty:
    if "ID" in db_consolidated_df.columns:
      db_consolidated_df["ID"] = pd.to_numeric(
          db_consolidated_df["ID"], errors="coerce"
      ).fillna(0)
      max_existing_id = int(db_consolidated_df["ID"].max())
    else:
      max_existing_id = 0

    for idx, row in db_consolidated_df.iterrows():
      if row["ID"] == 0:
        max_existing_id += 1
        db_consolidated_df.at[idx, "ID"] = max_existing_id

    final_df = db_consolidated_df.drop(columns=["Key"], errors="ignore")

    for col in COLUMNS_SCHEMA:
      if col not in final_df.columns:
        final_df[col] = ""

    final_df = final_df[COLUMNS_SCHEMA]
    final_df = final_df.sort_values(by="ID", ascending=False).reset_index(
        drop=True
    )

    worksheet.clear()
    worksheet.update(
        [final_df.columns.values.tolist()] + final_df.fillna("").values.tolist()
    )

  progres_bar.empty()
  status_text.empty()


worksheet = get_google_sheet()
if worksheet is None:
  st.error(
      "Impossible de se connecter à Google Sheets. Vérifie tes secrets dans"
      " Streamlit."
  )
  st.stop()


# --- 1. SYNCHRONISATION & IMPORT UNITAIRE PAR URL ---
st.markdown("---")
col_sync1, col_sync2 = st.columns([1.2, 2.8])

with col_sync1:
  st.markdown("**🔄 Synchronisation AutoScout24**")
  if st.button("🚀 Lancer le Scraper (40 Pages)", use_container_width=True):
    with st.spinner("🚀 Scraping et fusion intelligente anti-doublons..."):
      try:
        run_scraper_integrated(worksheet, max_pages=40)
        st.cache_data.clear()
        st.success("✨ Doublons fusionnés et base mise à jour !")
        st.rerun()
      except Exception as e:
        st.error(f"Erreur lors du scraping : {e}")
  st.caption(
      "Actualise les annonces AutoScout24 de la recherche et fusionne les"
      " doublons."
  )

with col_sync2:
  st.markdown(
      "**➕ Importer une annonce manuellement (AutoScout24 ou 2ememain.be)**"
  )
  with st.form(key="form_import_url", clear_on_submit=True):
    u_col1, u_col2 = st.columns([3, 1])
    with u_col1:
      url_manuelle = st.text_input(
          "URL de l'annonce",
          placeholder=(
              "https://www.2ememain.be/v/autos/... ou"
              " https://www.autoscout24.be/fr/offres/..."
          ),
          label_visibility="collapsed",
      )
    with u_col2:
      btn_import_url = st.form_submit_button(
          "📥 Ajouter l'annonce", use_container_width=True
      )

    if btn_import_url:
      if not url_manuelle.strip():
        st.warning("Veuillez coller une URL valide avant de valider.")
      else:
        with st.spinner("Extraction des infos et de la vignette..."):
          try:
            fiche_id, is_new, avertissement = add_single_url_to_sheet(
                worksheet, url_manuelle.strip()
            )
            st.cache_data.clear()
            st.session_state.active_id = fiche_id
            if avertissement:
              st.warning(avertissement)
            if is_new:
              st.success(f"✅ Fiche #{fiche_id} créée et ouverte ci-dessous !")
            else:
              st.info(
                  f"ℹ️ Annonce déjà présente en base : fiche #{fiche_id} mise"
                  " à jour et ouverte !"
              )
            st.rerun()
          except Exception as e:
            st.error(f"Erreur lors de l'importation : {e}")

st.markdown("---")


@st.cache_data(ttl=60)
def load_data_from_sheet():
  try:
    data = worksheet.get_all_records()
    df_loaded = pd.DataFrame(data) if data else pd.DataFrame()
    for c in COLUMNS_SCHEMA:
      if c not in df_loaded.columns:
        df_loaded[c] = ""
    return df_loaded[COLUMNS_SCHEMA]
  except Exception:
    return pd.DataFrame()


df = load_data_from_sheet()

if df.empty:
  st.warning(
      "⚠️ La base de données est vide. Veuillez lancer le scraper ou importer"
      " une annonce via URL ci-dessus."
  )
else:
  df["Page"] = (
      pd.to_numeric(df["Page"], errors="coerce").fillna(1).astype(int)
      if "Page" in df.columns
      else 1
  )

  for col in [
      "Statut",
      "Conseiller",
      "Dernière action",
      "Commentaires",
      "Téléphone",
      "Email",
      "Lien",
      "Vignette",
      "Titre",
      "Ville",
  ]:
    if col in df.columns:
      df[col] = (
          df[col].fillna("").astype(str).replace("nan", "").replace("<NA>", "")
      )

  # TRI INTELLIGENT : NON TRAITÉES EN PREMIER, TRAITÉES EN FIN DE LISTE
  df["Est_Traitee"] = df["Conseiller"].apply(
      lambda x: 0 if str(x).strip() in ["", "nan", "<NA>", "-"] else 1
  )
  df = df.sort_values(by=["Est_Traitee", "ID"], ascending=[True, False]).drop(
      columns=["Est_Traitee"], errors="ignore"
  )

  all_ids_int = [int(i) for i in df["ID"].tolist()]

  if (
      "active_id" not in st.session_state
      or st.session_state.active_id not in all_ids_int
  ):
    st.session_state.active_id = all_ids_int[0] if all_ids_int else 1

  # --- 2. FICHE PROSPECT DÉTAILLÉE & ENCADRÉ DOUBLONS SIMILAIRES À DROITE ---
  st.subheader("✏️ Fiche Prospect Détaillée")

  selected_id = st.selectbox(
      "Sélectionner une fiche à consulter / modifier (par ID)",
      all_ids_int,
      index=all_ids_int.index(st.session_state.active_id),
      format_func=lambda x: (
          f"ID #{x} - {df[df['ID'].astype(int) == x]['Titre'].values[0]}"
          f" ({df[df['ID'].astype(int) == x]['Prix'].values[0]} €)"
      ),
  )
  st.session_state.active_id = selected_id

  row_data = df[df["ID"].astype(int) == selected_id].iloc[0]

  col_main_fiche, col_side_dup = st.columns([2.35, 1.15], gap="large")

  with col_main_fiche:
    col_img, col_info1, col_info2 = st.columns([1.1, 1.9, 1.2])

    with col_img:
      vignette_url = str(row_data.get("Vignette", "")).strip()
      if vignette_url.startswith("http"):
        try:
          st.image(
              vignette_url,
              caption=f"Fiche #{selected_id}",
              use_container_width=True,
          )
        except Exception:
          st.caption("🖼️ Aperçu indisponible")
      else:
        st.caption("🖼️ Aucune vignette")

    with col_info1:
      st.markdown(f"**Véhicule :** {row_data['Titre']} ({row_data['Année']})")
      st.markdown(f"**Prix :** {row_data['Prix']} € | **KM :** {row_data['KM']} km")
      st.markdown(f"**Ville :** {row_data['Ville']}")

      derniere_action_actuelle = str(row_data.get("Dernière action", "")).strip()
      conseiller_actuel = str(row_data.get("Conseiller", "")).strip()
      if derniere_action_actuelle:
        st.info(
            f"🕒 Modifié le **{derniere_action_actuelle}**"
            + (f" par **{conseiller_actuel}**" if conseiller_actuel else "")
        )

    with col_info2:
      raw_link = str(row_data.get("Lien", "")).strip()
      if raw_link.startswith("/"):
        raw_link = f"https://www.autoscout24.be{raw_link}"

      has_link = raw_link.startswith("http://") or raw_link.startswith("https://")

      if has_link:
        btn_label = (
            "🔗 Ouvrir l'annonce sur 2ememain.be"
            if (
                "2ememain.be" in raw_link.lower()
                or "2dehands.be" in raw_link.lower()
            )
            else "🔗 Ouvrir l'annonce sur AutoScout24"
        )
        st.link_button(btn_label, raw_link, use_container_width=True)
      else:
        raw_title = str(row_data["Titre"])
        clean_query_text = re.sub(r"[^a-zA-Z0-9\s]", "", raw_title)
        words = clean_query_text.split()
        model_query = (
            " ".join(words[:2]) if len(words) >= 2 else clean_query_text
        )
        target_page = int(row_data["Page"])

        safe_query = urllib.parse.quote(model_query)
        fallback_url = (
            f"https://www.autoscout24.be/fr/lst?q={safe_query}&page={target_page}"
            "&fregfrom=2005&custtype=P&cy=B&damaged_listing=exclude&desc=1&kmto=200000"
            "&pe_category=1%2C2%2C3&powertype=kw&sort=age&ustate=N%2CU&zipr=20&atype=C&zip=59223&lat=50.7536&lon=3.12028"
        )
        st.link_button(
            f"🔍 Voir l'annonce sur AutoScout24 (Page {target_page})",
            fallback_url,
            use_container_width=True,
        )

    # Formulaire de modification de la fiche
    with st.form(key=f"form_prospect_{selected_id}"):
      f_col1, f_col2, f_col3, f_col4 = st.columns(4)

      with f_col1:
        current_tel = str(row_data.get("Téléphone", "")).strip()
        default_tel = (
            "+32 " if current_tel in ["", "Voir sur l'annonce"] else current_tel
        )
        nouveau_telephone = st.text_input(
            "📞 Téléphone / WhatsApp", value=default_tel
        )

      with f_col2:
        current_email = str(row_data.get("Email", "")).strip()
        nouvel_email = st.text_input(
            "📧 Adresse e-mail",
            value=current_email,
            placeholder="client@exemple.be",
        )

      with f_col3:
        conseillers_possibles = ["", "Ludo", "Elias", "Charliy", "Théo"]
        index_conseiller = (
            conseillers_possibles.index(conseiller_actuel)
            if conseiller_actuel in conseillers_possibles
            else 0
        )
        nouveau_conseiller = st.selectbox(
            "👤 Conseiller en charge",
            conseillers_possibles,
            index=index_conseiller,
        )

      with f_col4:
        statuts_possibles = [
            "",
            "Appel / répondeur",
            "Injoignable Tel",
            "Message via site",
            "Message WhatsApp",
            "Refus",
            "Non francophone",
            "Non conforme",
            "Annonce KO / Indisponible",
            "Mandat OK",
        ]
        current_statut = str(row_data.get("Statut", "")).strip()
        index_statut = (
            statuts_possibles.index(current_statut)
            if current_statut in statuts_possibles
            else 0
        )
        nouveau_statut = st.selectbox(
            "Statut de l'appel", statuts_possibles, index=index_statut
        )

      l_col1, l_col2 = st.columns(2)
      with l_col1:
        nouveau_lien = st.text_input(
            "🔗 Lien direct vers l'annonce (modifiable)", value=raw_link
        )
      with l_col2:
        nouvelle_vignette = st.text_input(
            "🖼️ URL de la vignette photo (modifiable)",
            value=vignette_url,
            placeholder="https://...",
        )

      current_comment = (
          str(row_data["Commentaires"])
          if pd.notna(row_data["Commentaires"])
          else ""
      )
      nouveau_commentaire = st.text_area(
          "Commentaire d'appel", value=current_comment
      )

      submit_button = st.form_submit_button(
          "💾 Enregistrer les modifications", use_container_width=True
      )

      if submit_button:
        date_heure_actuelle = datetime.now(ZoneInfo("Europe/Paris")).strftime(
            "%d/%m/%Y à %H:%M"
        )

        df.loc[df["ID"].astype(int) == selected_id, "Téléphone"] = str(
            nouveau_telephone
        )
        df.loc[df["ID"].astype(int) == selected_id, "Email"] = str(
            nouvel_email
        ).strip()
        df.loc[df["ID"].astype(int) == selected_id, "Lien"] = str(nouveau_lien)
        df.loc[df["ID"].astype(int) == selected_id, "Vignette"] = str(
            nouvelle_vignette
        ).strip()
        df.loc[df["ID"].astype(int) == selected_id, "Conseiller"] = str(
            nouveau_conseiller
        )
        df.loc[df["ID"].astype(int) == selected_id, "Statut"] = str(
            nouveau_statut
        )
        df.loc[df["ID"].astype(int) == selected_id, "Commentaires"] = str(
            nouveau_commentaire
        )
        df.loc[df["ID"].astype(int) == selected_id, "Dernière action"] = (
            date_heure_actuelle
        )

        df_save = df[COLUMNS_SCHEMA].copy()
        worksheet.clear()
        lignes_maj = [df_save.columns.values.tolist()] + df_save.values.tolist()
        worksheet.update(lignes_maj)
        st.cache_data.clear()

        st.success(
            f"Modifications enregistrées le {date_heure_actuelle} avec succès !"
        )
        st.rerun()

  # --- ENCADRÉ À DROITE : ANNONCES SIMILAIRES DÉJÀ RÉFÉRENCÉES ---
  with col_side_dup:
    with st.container(border=True):
      st.markdown("#### 🔍 Annonces similaires")
      similar_leads = find_similar_leads(df, row_data, max_results=6)

      if not similar_leads:
        st.info("Aucun doublon potentiel détecté pour cette annonce.")
      else:
        st.caption(
            f"**{len(similar_leads)} fiche(s) similaire(s)** trouvée(s)."
            " Cochez celles à fusionner avec **#{selected_id}** :"
        )
        checked_dup_ids = []
        for sim in similar_leads:
          sim_id = sim["ID"]
          cons_badge = f" • 👤 {sim['Conseiller']}" if sim["Conseiller"] else ""
          stat_badge = f" ({sim['Statut']})" if sim["Statut"] else ""
          label_cb = (
              f"**#{sim_id}** - {sim['Titre']} ({sim['Année']})\n"
              f"💶 {sim['Prix']} € | 🛣️ {sim['KM']} km{cons_badge}{stat_badge}"
          )
          if st.checkbox(
              label_cb,
              key=f"chk_sim_{selected_id}_{sim_id}",
              help=f"Critères : {sim['Motif']}",
          ):
            checked_dup_ids.append(sim_id)
          st.caption(f"↳ *{sim['Motif']}*")

        if st.button(
            f"🔀 Fusionner avec #{selected_id}",
            key=f"btn_merge_side_{selected_id}",
            disabled=len(checked_dup_ids) == 0,
            use_container_width=True,
            type="primary",
        ):
          with st.spinner("Fusion des fiches sélectionnées..."):
            try:
              ids_to_merge = [selected_id] + checked_dup_ids
              kept_id, removed_ids = merge_selected_leads(
                  worksheet, df, ids_to_merge
              )
              st.cache_data.clear()
              st.session_state.active_id = kept_id
              st.success(
                  f"✅ Fiche #{kept_id} consolidée (doublon(s)"
                  f" #{', #'.join(str(i) for i in removed_ids)} supprimé(s))."
              )
              st.rerun()
            except Exception as e:
              st.error(f"Erreur lors de la fusion : {e}")

  st.markdown("---")

  # --- 3. MOTEUR DE RECHERCHE AVANCÉ & FILTRES MULTICRITÈRES ---
  st.subheader("🔍 Filtres & Recherche Avancée")

  with st.expander("🛠️ Affiner les critères de recherche", expanded=True):
    fc1, fc2 = st.columns(2)

    with fc1:
      tous_conseillers = ["Tous"] + sorted(
          list(
              set(
                  df["Conseiller"]
                  .astype(str)
                  .str.strip()
                  .replace("", "Non assigné")
                  .tolist()
              )
          )
      )
      filtre_conseiller = st.selectbox(
          "👤 Conseiller", tous_conseillers, index=0
      )

    with fc2:
      tous_statuts = ["Tous"] + statuts_possibles[1:]
      filtre_statut = st.selectbox("📋 Statut d'appel", tous_statuts, index=0)

    fc3, fc4, fc5 = st.columns(3)

    with fc3:
      recherche_texte = st.text_input(
          "🔤 Mot-clé libre (Titre, Email, Ville, 2ememain...)", ""
      )

    with fc4:
      recherche_telephone = st.text_input(
          "📞 Recherche Téléphone", "", placeholder="Ex: 0475 ou +32..."
      )

    with fc5:

      def clean_price_val(val):
        try:
          cleaned = re.sub(r"[^\d]", "", str(val))
          return int(cleaned) if cleaned else -1
        except Exception:
          return -1

      prix_numeriques = df["Prix"].apply(clean_price_val)
      valid_prices = prix_numeriques[prix_numeriques != -1]

      min_p_db = int(valid_prices.min()) if not valid_prices.empty else 0
      max_p_db = int(valid_prices.max()) if not valid_prices.empty else 50000

      filtre_prix = st.slider(
          "💶 Fourchette de prix (€)",
          min_value=0,
          max_value=max(100000, max_p_db),
          value=(0, max(100000, max_p_db)),
          step=500,
      )

  df_filtered = df.copy()

  if filtre_conseiller != "Tous":
    if filtre_conseiller == "Non assigné":
      df_filtered = df_filtered[
          df_filtered["Conseiller"]
          .astype(str)
          .str.strip()
          .isin(["", "nan", "<NA>", "-"])
      ]
    else:
      df_filtered = df_filtered[df_filtered["Conseiller"] == filtre_conseiller]

  if filtre_statut != "Tous":
    df_filtered = df_filtered[df_filtered["Statut"] == filtre_statut]

  if recherche_texte.strip():
    q = recherche_texte.strip()
    df_filtered = df_filtered[
        df_filtered.astype(str)
        .apply(lambda x: x.str.contains(q, case=False))
        .any(axis=1)
    ]

  if recherche_telephone.strip():
    q_tel = recherche_telephone.strip()
    df_filtered["Téléphone"] = df_filtered["Téléphone"].fillna("").astype(str)
    df_filtered = df_filtered[
        df_filtered["Téléphone"].str.contains(q_tel, case=False, na=False)
    ]

  df_filtered["Prix_Num"] = df_filtered["Prix"].apply(clean_price_val)
  df_filtered = df_filtered[
      (df_filtered["Prix_Num"] == -1)
      | (
          (df_filtered["Prix_Num"] >= filtre_prix[0])
          & (df_filtered["Prix_Num"] <= filtre_prix[1])
      )
  ]
  df_filtered = df_filtered.drop(columns=["Prix_Num"], errors="ignore")

  if "page_tableau" not in st.session_state:
    st.session_state.page_tableau = 1

  st.subheader(
      f"📋 Liste filtrée des annonces ({len(df_filtered)} résultats trouvés)"
  )

  # --- FUSION MANUELLE GLOBALE (EN SECOURS) ---
  with st.expander(
      "🔀 Fusion manuelle libre (si deux fiches ont des titres très différents)",
      expanded=False,
  ):
    st.caption(
        "Sélectionnez plusieurs fiches : la plus récente (ID le plus élevé)"
        " conserve son prix, son kilométrage, son lien et sa vignette, tandis"
        " que le conseiller, le statut et les commentaires sont cumulés."
    )
    options_fusion = {
        int(r["ID"]): (
            f"#{int(r['ID'])} | {r['Titre']} ({r['Année']}) - {r['KM']} km -"
            f" {r['Prix']} €"
            + (f" [{r['Conseiller']}]" if str(r["Conseiller"]).strip() else "")
        )
        for _, r in df_filtered.iterrows()
    }
    ids_selectionnes_fusion = st.multiselect(
        "Fiches à fusionner",
        options=list(options_fusion.keys()),
        format_func=lambda x: options_fusion.get(x, str(x)),
    )
    if st.button(
        "🔀 Fusionner les fiches sélectionnées",
        disabled=len(ids_selectionnes_fusion) < 2,
    ):
      with st.spinner("Fusion des fiches et mise à jour de Google Sheets..."):
        try:
          kept_id, removed_ids = merge_selected_leads(
              worksheet, df, ids_selectionnes_fusion
          )
          st.cache_data.clear()
          st.session_state.active_id = kept_id
          st.success(
              f"✅ Fiche #{kept_id} mise à jour et consolidée (fiche(s)"
              f" #{', #'.join(str(i) for i in removed_ids)} fusionnée(s))."
          )
          st.rerun()
        except Exception as e:
          st.error(f"Erreur lors de la fusion : {e}")

  items_par_page = 15
  total_lignes = len(df_filtered)
  total_pages = max(1, (total_lignes + items_par_page - 1) // items_par_page)

  if st.session_state.page_tableau > total_pages:
    st.session_state.page_tableau = total_pages

  col_fl1, col_fl2, col_fl3 = st.columns([1, 2, 1])
  with col_fl1:
    if st.button("⬅️ Précédent", use_container_width=True):
      if st.session_state.page_tableau > 1:
        st.session_state.page_tableau -= 1
        st.rerun()
  with col_fl2:
    st.markdown(
        f"<h4 style='text-align: center; margin: 0;'>Page"
        f" {st.session_state.page_tableau} / {total_pages} (Annonces"
        f" {(st.session_state.page_tableau-1)*items_par_page + 1} à"
        f" {min(st.session_state.page_tableau*items_par_page, total_lignes)}"
        f" sur {total_lignes})</h4>",
        unsafe_allow_html=True,
    )
  with col_fl3:
    if st.button("Suivant ➡️", use_container_width=True):
      if st.session_state.page_tableau < total_pages:
        st.session_state.page_tableau += 1
        st.rerun()

  debut_idx = (st.session_state.page_tableau - 1) * items_par_page
  fin_idx = min(debut_idx + items_par_page, total_lignes)
  df_page = df_filtered.iloc[debut_idx:fin_idx].copy()

  h_id, h_titre, h_annee, h_km, h_prix, h_statut, h_cons, h_act = st.columns(
      [0.6, 3.2, 0.8, 1, 1, 1.4, 1.1, 0.8]
  )
  with h_id:
    st.markdown("**ID**")
  with h_titre:
    st.markdown("**Titre**")
  with h_annee:
    st.markdown("**Année**")
  with h_km:
    st.markdown("**KM**")
  with h_prix:
    st.markdown("**Prix**")
  with h_statut:
    st.markdown("**Statut**")
  with h_cons:
    st.markdown("**Conseiller**")
  with h_act:
    st.markdown("**Ouvrir**")

  st.markdown("---")

  if df_page.empty:
    st.info("Aucune annonce ne correspond aux filtres sélectionnés.")
  else:
    for _, row in df_page.iterrows():
      vid = int(row["ID"])
      c_id, c_titre, c_annee, c_km, c_prix, c_statut, c_cons, c_act = (
          st.columns([0.6, 3.2, 0.8, 1, 1, 1.4, 1.1, 0.8])
      )

      with c_id:
        st.markdown(f"**#{vid}**")
      with c_titre:
        badge_img = " 🖼️" if str(row.get("Vignette", "")).strip() else ""
        st.markdown(f"🚗 {row['Titre']}{badge_img}")
      with c_annee:
        st.markdown(f"{row['Année']}")
      with c_km:
        st.markdown(f"{row['KM']} km")
      with c_prix:
        st.markdown(f"**{row['Prix']} €**")
      with c_statut:
        statut_txt = row["Statut"] if row["Statut"] else "Non contacté"
        st.markdown(f"*{statut_txt}*")
      with c_cons:
        cons_txt = row["Conseiller"] if row["Conseiller"] else "-"
        st.markdown(f"👤 {cons_txt}")
      with c_act:
        if st.button("👁️", key=f"btn_open_filter_{vid}"):
          st.session_state.active_id = vid
          st.rerun()

  # --- 4. TOUT EN BAS : RAPPORT DE PROSPECTION ET EXPORTATION PDF ---
  st.markdown("---")


  def parse_french_date(date_str):
    """Extrait la date sous forme datetime.date depuis le format 'DD/MM/YYYY à HH:MM'."""
    if not date_str or not isinstance(date_str, str):
      return None
    try:
      clean_date = date_str.split(" à ")[0].strip()
      return datetime.strptime(clean_date, "%d/%m/%Y").date()
    except Exception:
      return None


  def generate_pdf_report(df_to_export, date_debut, date_fin, selected_cons):
    """Génère un document PDF avec 1 fiche de prospect complète par page."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=36,
        leftMargin=36,
        topMargin=36,
        bottomMargin=36,
    )
    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "DocTitle",
        parent=styles["Heading1"],
        fontSize=20,
        leading=24,
        textColor=colors.HexColor("#1E3A8A"),
        spaceAfter=10,
    )
    sub_style = ParagraphStyle(
        "SubTitle",
        parent=styles["Normal"],
        fontSize=11,
        textColor=colors.HexColor("#4B5563"),
        spaceAfter=15,
    )
    header_style = ParagraphStyle(
        "CardHeader",
        parent=styles["Heading2"],
        fontSize=14,
        leading=18,
        textColor=colors.HexColor("#1E3A8A"),
        spaceAfter=8,
    )
    body_bold = ParagraphStyle(
        "BodyBold",
        parent=styles["Normal"],
        fontSize=10,
        leading=14,
        fontName="Helvetica-Bold",
    )
    body_normal = ParagraphStyle(
        "BodyNormal", parent=styles["Normal"], fontSize=10, leading=14
    )

    story = []

    story.append(Paragraph("🚗 AGENCE SWITCH AUTO - RONCQ", title_style))
    period_txt = (
        f"Période du {date_debut.strftime('%d/%m/%Y')} au"
        f" {date_fin.strftime('%d/%m/%Y')}"
    )
    cons_txt = (
        f" | Conseiller : {selected_cons}"
        if selected_cons != "Tous les conseillers"
        else " | Tous les conseillers"
    )
    story.append(
        Paragraph(
            f"<b>Rapport de Prospection PDF</b> - {period_txt}{cons_txt}<br/>Nombre"
            f" de fiches traitées : <b>{len(df_to_export)}</b>",
            sub_style,
        )
    )
    story.append(
        HRFlowable(
            width="100%",
            thickness=1.5,
            color=colors.HexColor("#1E3A8A"),
            spaceAfter=20,
        )
    )

    first_card = True

    for _, row in df_to_export.iterrows():
      if not first_card:
        story.append(PageBreak())
      else:
        first_card = False

      story.append(
          Paragraph(
              f"FICHE PROSPECT #{row['ID']} - {row['Titre']}", header_style
          )
      )
      story.append(
          HRFlowable(
              width="100%",
              thickness=0.5,
              color=colors.HexColor("#CBD5E1"),
              spaceAfter=12,
          )
      )

      data_vehicule = [
          [
              Paragraph("Prix :", body_bold),
              Paragraph(f"{row['Prix']} €", body_normal),
              Paragraph("Année :", body_bold),
              Paragraph(f"{row['Année']}", body_normal),
          ],
          [
              Paragraph("Kilométrage :", body_bold),
              Paragraph(f"{row['KM']} km", body_normal),
              Paragraph("Ville :", body_bold),
              Paragraph(f"{row['Ville']}", body_normal),
          ],
      ]
      t_vehicule = Table(data_vehicule, colWidths=[100, 160, 100, 160])
      t_vehicule.setStyle(
          TableStyle([
              (
                  "BACKGROUND",
                  (0, 0),
                  (-1, -1),
                  colors.HexColor("#F8FAFC"),
              ),
              ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
              ("PADDING", (0, 0), (-1, -1), 6),
          ])
      )
      story.append(t_vehicule)
      story.append(Spacer(1, 15))

      data_prospe = [
          [
              Paragraph("Conseiller :", body_bold),
              Paragraph(f"{row['Conseiller'] or '-'}", body_normal),
          ],
          [
              Paragraph("Statut d'appel :", body_bold),
              Paragraph(f"{row['Statut'] or 'Non spécifié'}", body_normal),
          ],
          [
              Paragraph("Téléphone / WhatsApp :", body_bold),
              Paragraph(f"{row['Téléphone'] or '-'}", body_normal),
          ],
          [
              Paragraph("Adresse e-mail :", body_bold),
              Paragraph(f"{row.get('Email', '') or '-'}", body_normal),
          ],
          [
              Paragraph("Dernière action :", body_bold),
              Paragraph(f"{row['Dernière action'] or '-'}", body_normal),
          ],
          [
              Paragraph("Lien de l'annonce :", body_bold),
              Paragraph(
                  f"<font color='blue'><u>{row['Lien']}</u></font>"
                  if row["Lien"]
                  else "-",
                  body_normal,
              ),
          ],
      ]
      t_prospe = Table(data_prospe, colWidths=[150, 370])
      t_prospe.setStyle(
          TableStyle([
              ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
              ("PADDING", (0, 0), (-1, -1), 6),
              ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F1F5F9")),
          ])
      )
      story.append(t_prospe)
      story.append(Spacer(1, 15))

      story.append(
          Paragraph("<b>Commentaires d'appel / Historique :</b>", body_bold)
      )
      story.append(Spacer(1, 5))
      comment_txt = (
          row["Commentaires"]
          if str(row["Commentaires"]).strip()
          else "Aucun commentaire saisi."
      )

      data_comm = [[Paragraph(comment_txt.replace("\n", "<br/>"), body_normal)]]
      t_comm = Table(data_comm, colWidths=[520])
      t_comm.setStyle(
          TableStyle([
              ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FFFBEB")),
              ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#FDE68A")),
              ("PADDING", (0, 0), (-1, -1), 10),
          ])
      )
      story.append(t_comm)

    doc.build(story)
    buffer.seek(0)
    return buffer


  with st.expander(
      "📊 Rapport & Exportation PDF des fiches traitées", expanded=False
  ):
    st.markdown(
        "Extrayez les fiches ayant un traçage sous forme de **fiches PDF"
        " individuelles** (1 fiche par page)."
    )

    c_pdf1, c_pdf2, c_pdf3 = st.columns(3)

    today = datetime.now(ZoneInfo("Europe/Paris")).date()
    default_start = today.replace(day=1)

    with c_pdf1:
      date_debut = st.date_input("Date de début", value=default_start)
    with c_pdf2:
      date_fin = st.date_input("Date de fin", value=today)
    with c_pdf3:
      liste_conseillers = [
          "Tous les conseillers",
          "Ludo",
          "Elias",
          "Charliy",
          "Théo",
      ]
      selected_cons = st.selectbox("Filtrer par conseiller", liste_conseillers)

    df["Parsed_Date"] = df["Dernière action"].apply(parse_french_date)

    df_pdf = df[
        (df["Parsed_Date"].notna())
        | (df["Conseiller"].str.strip() != "")
        | (df["Statut"].str.strip() != "")
        | (df["Commentaires"].str.strip() != "")
    ].copy()

    if date_debut and date_fin:
      df_pdf = df_pdf[
          (df_pdf["Parsed_Date"].isna())
          | (
              (df_pdf["Parsed_Date"] >= date_debut)
              & (df_pdf["Parsed_Date"] <= date_fin)
          )
      ]

    if selected_cons != "Tous les conseillers":
      df_pdf = df_pdf[df_pdf["Conseiller"] == selected_cons]

    if df_pdf.empty:
      st.warning(
          "Aucune fiche traitée ne correspond aux critères sélectionnés."
      )
    else:
      st.info(
          f"📌 **{len(df_pdf)} fiches** prêtes pour la génération du rapport"
          " PDF."
      )

      pdf_buffer = generate_pdf_report(
          df_pdf, date_debut, date_fin, selected_cons
      )

      filename = (
          f"rapport_prospection_{date_debut.strftime('%Y%m%d')}_{date_fin.strftime('%Y%m%d')}.pdf"
      )

      st.download_button(
          label="📥 Télécharger le Rapport PDF complet",
          data=pdf_buffer,
          file_name=filename,
          mime="application/pdf",
          use_container_width=True,
      )
    HRFlowable,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)
import requests
import streamlit as st

st.set_page_config(
    page_title="Tracker Vendeurs Belges", page_icon="🚗", layout="wide"
)

SHEET_ID = "1uMm1bqAnVb7Qro8biw7xX6NT4QdURD5ILOQy3CwGy_4"

COLUMNS_SCHEMA = [
    "ID",
    "Titre",
    "Année",
    "KM",
    "Prix",
    "Ville",
    "Téléphone",
    "Email",
    "Lien",
    "Vignette",
    "Page",
    "Statut",
    "Conseiller",
    "Dernière action",
    "Commentaires",
]


@st.cache_resource
def get_google_sheet():
  try:
    if hasattr(st, "secrets") and "gcp_service_account" in st.secrets:
      creds_dict = dict(st.secrets["gcp_service_account"])
    else:
      json_path = ".streamlit/secret.json"
      with open(json_path, "r", encoding="utf-8") as f:
        creds_dict = json.load(f)

    if "private_key" in creds_dict:
      pk = str(creds_dict["private_key"])
      pk = pk.replace("\\n", "\n").replace("\\\\n", "\n")
      if "-----BEGIN PRIVATE KEY-----" in pk and "\n" not in pk:
        pk = pk.replace(
            "-----BEGIN PRIVATE KEY-----", "-----BEGIN PRIVATE KEY-----\n"
        ).replace("-----END PRIVATE KEY-----", "\n-----END PRIVATE KEY-----")
      creds_dict["private_key"] = pk

    creds = service_account.Credentials.from_service_account_info(
        creds_dict,
        scopes=[
            "https://www.googleapis.com/auth/spreadsheets",
            "https://www.googleapis.com/auth/drive",
        ],
    )
    gc = gspread.authorize(creds)
    sh = gc.open_by_key(SHEET_ID)
    return sh.get_worksheet(0)
  except Exception as e:
    st.error(f"Erreur de connexion Google Sheets : {e}")
    return None


st.title("🚗 Tracker Vendeurs Belges - Particuliers")
st.markdown(
    "**Sources :** AutoScout24 (Scraping auto + URL) & 2ememain.be (Import"
    " URL) | **Zone :** Frontière Belge (Roncq)"
)

BASE_URL = "https://www.autoscout24.be/fr/lst?fregfrom=2005&custtype=P&cy=B&damaged_listing=exclude&desc=1&kmto=200000&pe_category=1%2C2%2C3&powertype=kw&sort=age&ustate=N%2CU&zipr=20&atype=C&zip=59223&lat=50.7536&lon=3.12028"


def clean_text_key(text):
  """Nettoie une chaîne pour en faire une clé de fusion ultra-robuste."""
  if not text:
    return ""
  return re.sub(r"[^a-z0-9]", "", str(text).lower())


def extract_thumbnail_from_soup(soup):
  """Extrait l'URL de la vignette principale depuis og:image ou JSON-LD."""
  og_img = soup.find("meta", property="og:image")
  if og_img and og_img.get("content"):
    img_url = str(og_img["content"]).strip()
    if img_url.startswith("http"):
      return img_url

  for script in soup.find_all("script", type="application/ld+json"):
    try:
      raw_json = script.string
      if not raw_json:
        continue
      ld_data = json.loads(raw_json)
      items = ld_data if isinstance(ld_data, list) else [ld_data]
      for item in items:
        if not isinstance(item, dict):
          continue
        img_field = item.get("image")
        if isinstance(img_field, str) and img_field.startswith("http"):
          return img_field
        if isinstance(img_field, list) and img_field:
          first_img = img_field[0]
          if isinstance(first_img, str) and first_img.startswith("http"):
            return first_img
          if isinstance(first_img, dict) and str(first_img.get("url", "")).startswith("http"):
            return str(first_img["url"])
    except Exception:
      continue

  return ""


def parse_single_autoscout_url(url):
  """Scrape une page d'annonce AutoScout24 unitaire via JSON-LD, HTML et vignette."""
  headers = {
      "User-Agent": (
          "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML,"
          " like Gecko) Chrome/122.0.0.0 Safari/537.36"
      ),
      "Accept-Language": "fr-FR,fr;q=0.9,nl;q=0.8",
  }
  clean_url = url.strip().split("?")[0]
  response = requests.get(clean_url, headers=headers, timeout=15)
  if response.status_code != 200:
    raise ValueError(
        f"Impossible d'accéder à l'annonce AutoScout24 (Code HTTP"
        f" {response.status_code})."
    )

  soup = BeautifulSoup(response.text, "html.parser")

  titre = ""
  annee = "N/C"
  km = "N/C"
  prix = "N/C"
  ville = "Belgique (AutoScout24)"
  vignette = extract_thumbnail_from_soup(soup)

  for script in soup.find_all("script", type="application/ld+json"):
    try:
      raw_json = script.string
      if not raw_json:
        continue
      ld_data = json.loads(raw_json)
      items = ld_data if isinstance(ld_data, list) else [ld_data]
      for item in items:
        if not isinstance(item, dict):
          continue
        item_type = str(item.get("@type", ""))
        if any(t in item_type for t in ["Car", "Vehicle", "Product"]):
          if item.get("name"):
            titre = str(item["name"]).strip()

          offers = item.get("offers", {})
          if isinstance(offers, list) and offers:
            offers = offers[0]
          if isinstance(offers, dict) and offers.get("price"):
            p_clean = re.sub(r"[^\d]", "", str(offers["price"]))
            if p_clean:
              prix = p_clean

          mileage = item.get("mileageFromOdometer", {})
          if isinstance(mileage, dict) and mileage.get("value"):
            km_clean = re.sub(r"[^\d]", "", str(mileage["value"]))
            if km_clean:
              km = km_clean
          elif mileage:
            km_clean = re.sub(r"[^\d]", "", str(mileage))
            if km_clean:
              km = km_clean

          reg_date = (
              item.get("dateVehicleFirstRegistered")
              or item.get("vehicleModelDate")
              or item.get("productionDate")
          )
          if reg_date:
            match_y = re.search(r"(19|20)\d{2}", str(reg_date))
            if match_y:
              annee = match_y.group(0)

          seller = (
              offers.get("seller", {}) if isinstance(offers, dict) else {}
          )
          address = (
              seller.get("address", {}) if isinstance(seller, dict) else {}
          )
          if isinstance(address, dict):
            loc = address.get("addressLocality", "")
            postal = address.get("postalCode", "")
            if loc or postal:
              ville = f"{postal} {loc}".strip()
    except Exception:
      continue

  if not titre:
    h1 = soup.find("h1")
    if h1:
      titre = " ".join(h1.get_text(" ", strip=True).split())
    elif soup.title:
      titre = soup.title.text.split("|")[0].split("-")[0].strip()

  page_text = soup.get_text(" | ")

  if prix == "N/C":
    match_p = re.search(r"€\s*([\d\.\s]{3,10})|([\d\.\s]{3,10})\s*€", page_text)
    if match_p:
      raw_p = match_p.group(1) or match_p.group(2)
      cleaned_p = re.sub(r"[^\d]", "", raw_p)
      if cleaned_p:
        prix = cleaned_p

  if km == "N/C":
    match_km = re.search(r"([\d\.\s]{1,9})\s*km\b", page_text, re.IGNORECASE)
    if match_km:
      cleaned_km = re.sub(r"[^\d]", "", match_km.group(1))
      if cleaned_km:
        km = cleaned_km

  if annee == "N/C":
    match_an = re.search(r"\b\d{2}/((?:19|20)\d{2})\b", page_text)
    if match_an:
      annee = match_an.group(1)

  if not titre:
    titre = "Véhicule AutoScout (Import URL)"

  return {
      "Titre": titre,
      "Année": annee,
      "KM": km,
      "Prix": prix,
      "Ville": ville,
      "Téléphone": "Voir sur l'annonce",
      "Email": "",
      "Lien": clean_url,
      "Vignette": vignette,
      "Page": 0,
  }


def parse_single_2ememain_url(url):
  """Scrape une page d'annonce unitaire sur 2ememain.be / 2dehands.be (sans données vendeur)."""
  headers = {
      "User-Agent": (
          "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML,"
          " like Gecko) Chrome/124.0.0.0 Safari/537.36"
      ),
      "Accept": (
          "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8"
      ),
      "Accept-Language": "fr-BE,fr;q=0.9,nl-BE;q=0.8,nl;q=0.7",
      "Referer": "https://www.2ememain.be/",
  }
  clean_url = url.strip().split("?")[0]
  response = requests.get(clean_url, headers=headers, timeout=15)

  if response.status_code in [403, 429]:
    raise ValueError(
        f"2ememain a bloqué l'accès automatique (Code HTTP {response.status_code})."
        " Réessayez dans quelques instants."
    )
  if response.status_code != 200:
    raise ValueError(
        f"Impossible d'accéder à l'annonce 2ememain (Code HTTP"
        f" {response.status_code})."
    )

  soup = BeautifulSoup(response.text, "html.parser")

  titre = ""
  annee = "N/C"
  km = "N/C"
  prix = "N/C"
  ville = "Belgique (2ememain)"
  vignette = extract_thumbnail_from_soup(soup)

  for script in soup.find_all("script", type="application/ld+json"):
    try:
      raw_json = script.string
      if not raw_json:
        continue
      ld_data = json.loads(raw_json)
      items = ld_data if isinstance(ld_data, list) else [ld_data]
      for item in items:
        if not isinstance(item, dict):
          continue
        item_type = str(item.get("@type", ""))
        if any(t in item_type for t in ["Car", "Vehicle", "Product"]):
          if item.get("name"):
            titre = str(item["name"]).strip()
          offers = item.get("offers", {})
          if isinstance(offers, list) and offers:
            offers = offers[0]
          if isinstance(offers, dict) and offers.get("price"):
            p_clean = re.sub(r"[^\d]", "", str(offers["price"]))
            if p_clean:
              prix = p_clean
          mileage = item.get("mileageFromOdometer", {})
          if isinstance(mileage, dict) and mileage.get("value"):
            km_clean = re.sub(r"[^\d]", "", str(mileage["value"]))
            if km_clean:
              km = km_clean
          reg_date = (
              item.get("dateVehicleFirstRegistered")
              or item.get("vehicleModelDate")
              or item.get("productionDate")
          )
          if reg_date:
            match_y = re.search(r"(19|20)\d{2}", str(reg_date))
            if match_y:
              annee = match_y.group(0)
    except Exception:
      continue

  if not titre:
    h1 = soup.find("h1")
    if h1:
      titre = " ".join(h1.get_text(" ", strip=True).split())
    elif soup.title:
      titre = soup.title.text.split("-")[0].strip()

  page_text = soup.get_text(" | ")

  if prix == "N/C":
    match_p = re.search(r"€\s*([\d\.\s]{3,10})|([\d\.\s]{3,10})\s*€", page_text)
    if match_p:
      raw_p = match_p.group(1) or match_p.group(2)
      cleaned_p = re.sub(r"[^\d]", "", raw_p)
      if cleaned_p:
        prix = cleaned_p

  if annee == "N/C":
    match_an = re.search(
        r"(?:Année de fabrication|Bouwjaar|Année)\s*\|\s*((?:19|20)\d{2})",
        page_text,
        re.IGNORECASE,
    )
    if match_an:
      annee = match_an.group(1)
    else:
      match_slug = re.search(r"-(20\d{2})(?:/|$)", clean_url)
      if match_slug:
        annee = match_slug.group(1)

  if km == "N/C":
    match_km = re.search(
        r"(?:Kilométrage|Kilometerstand)\s*\|\s*([\d\.\s]{1,9})\s*km",
        page_text,
        re.IGNORECASE,
    )
    if not match_km:
      match_km = re.search(r"\b([\d\.]{4,9})\s*km\b", page_text, re.IGNORECASE)
    if match_km:
      cleaned_km = re.sub(r"[^\d]", "", match_km.group(1))
      if cleaned_km:
        km = cleaned_km

  match_ville = re.search(
      r"\|\s*([A-ZÀ-Ÿa-zà-ÿ\-\s]{2,30})\s*·\s*\d+\s*km", page_text
  )
  if match_ville:
    ville_candidate = match_ville.group(1).strip()
    if ville_candidate:
      ville = f"{ville_candidate} (2ememain)"

  if not titre:
    titre = "Véhicule 2ememain (Import URL)"

  return {
      "Titre": titre,
      "Année": annee,
      "KM": km,
      "Prix": prix,
      "Ville": ville,
      "Téléphone": "Voir sur l'annonce",
      "Email": "",
      "Lien": clean_url,
      "Vignette": vignette,
      "Page": 0,
  }


def add_single_url_to_sheet(worksheet, url_input):
  """Détecte la source (AutoScout24 ou 2ememain), extrait l'annonce et l'ajoute dans Google Sheets."""
  url_lower = url_input.lower()
  if "autoscout24" in url_lower:
    scraped_item = parse_single_autoscout_url(url_input)
  elif "2ememain.be" in url_lower or "2dehands.be" in url_lower:
    scraped_item = parse_single_2ememain_url(url_input)
  else:
    raise ValueError(
        "URL non reconnue. Veuillez coller un lien provenant d'AutoScout24 ou"
        " de 2ememain.be."
    )

  try:
    data = worksheet.get_all_records()
  except Exception:
    data = []

  db_df = pd.DataFrame(data) if data else pd.DataFrame(columns=COLUMNS_SCHEMA)
  for col in COLUMNS_SCHEMA:
    if col not in db_df.columns:
      db_df[col] = ""

  new_key = (
      f"{clean_text_key(scraped_item['Titre'])}_{scraped_item['Année']}_{scraped_item['KM']}"
  )
  clean_target_link = scraped_item["Lien"].rstrip("/")

  if not db_df.empty:
    db_df["ID"] = (
        pd.to_numeric(db_df["ID"], errors="coerce").fillna(0).astype(int)
    )
    for idx, row in db_df.iterrows():
      existing_link = str(row.get("Lien", "")).strip().split("?")[0].rstrip("/")
      existing_key = (
          f"{clean_text_key(row.get('Titre', ''))}_"
          f"{str(row.get('Année', '')).strip()}_"
          f"{str(row.get('KM', '')).strip()}"
      )
      if (existing_link and existing_link == clean_target_link) or (
          new_key and existing_key == new_key
      ):
        if scraped_item["Prix"] not in ["", "N/C"]:
          db_df.at[idx, "Prix"] = scraped_item["Prix"]
        db_df.at[idx, "Lien"] = scraped_item["Lien"]
        if scraped_item.get("Vignette"):
          db_df.at[idx, "Vignette"] = scraped_item["Vignette"]
        db_df = db_df[COLUMNS_SCHEMA]
        worksheet.clear()
        worksheet.update(
            [db_df.columns.values.tolist()] + db_df.fillna("").values.tolist()
        )
        return int(row["ID"]), False

  max_id = int(db_df["ID"].max()) if not db_df.empty else 0
  new_id = max_id + 1

  new_row = {
      "ID": new_id,
      "Titre": scraped_item["Titre"],
      "Année": scraped_item["Année"],
      "KM": scraped_item["KM"],
      "Prix": scraped_item["Prix"],
      "Ville": scraped_item["Ville"],
      "Téléphone": scraped_item["Téléphone"],
      "Email": "",
      "Lien": scraped_item["Lien"],
      "Vignette": scraped_item.get("Vignette", ""),
      "Page": 0,
      "Statut": "",
      "Conseiller": "",
      "Dernière action": "",
      "Commentaires": "",
  }

  db_df = pd.concat([pd.DataFrame([new_row]), db_df], ignore_index=True)
  db_df = (
      db_df[COLUMNS_SCHEMA]
      .sort_values(by="ID", ascending=False)
      .reset_index(drop=True)
  )

  worksheet.clear()
  worksheet.update(
      [db_df.columns.values.tolist()] + db_df.fillna("").values.tolist()
  )
  return new_id, True


def merge_selected_leads(worksheet, full_df, selected_ids):
  """Fusionne manuellement plusieurs fiches en conservant la plus récente pour les données véhicule."""
  if len(selected_ids) < 2:
    raise ValueError("Sélectionnez au moins 2 fiches à fusionner.")

  df_work = full_df.copy()
  df_work["ID_Int"] = (
      pd.to_numeric(df_work["ID"], errors="coerce").fillna(0).astype(int)
  )

  subset = df_work[df_work["ID_Int"].isin(selected_ids)].copy()
  if len(subset) < 2:
    raise ValueError("Impossible de retrouver les fiches sélectionnées.")

  # La fiche la plus récente est celle avec l'ID le plus élevé
  subset_sorted = subset.sort_values(by="ID_Int", ascending=False)
  primary = subset_sorted.iloc[0].to_dict()
  others = subset_sorted.iloc[1:]

  # Cumul des commentaires sans doublons
  comments_list = []
  for _, r in subset_sorted.iterrows():
    c_txt = str(r.get("Commentaires", "")).strip()
    if c_txt and c_txt not in comments_list:
      comments_list.append(c_txt)
  merged_comment = "\n---\n".join(comments_list)

  # Conservation du conseiller (priorité à la fiche la plus récente, sinon les autres)
  conseiller_final = str(primary.get("Conseiller", "")).strip()
  if not conseiller_final:
    for _, r in others.iterrows():
      c_val = str(r.get("Conseiller", "")).strip()
      if c_val:
        conseiller_final = c_val
        break

  # Conservation du statut (priorité à la fiche la plus récente, sinon les autres)
  statut_final = str(primary.get("Statut", "")).strip()
  if not statut_final:
    for _, r in others.iterrows():
      s_val = str(r.get("Statut", "")).strip()
      if s_val:
        statut_final = s_val
        break

  # Complétion Téléphone et Email si manquants sur la fiche la plus récente
  tel_final = str(primary.get("Téléphone", "")).strip()
  if tel_final in ["", "+32", "+32 ", "Voir sur l'annonce"]:
    for _, r in others.iterrows():
      t_val = str(r.get("Téléphone", "")).strip()
      if t_val and t_val not in ["", "+32", "+32 ", "Voir sur l'annonce"]:
        tel_final = t_val
        break

  email_final = str(primary.get("Email", "")).strip()
  if not email_final:
    for _, r in others.iterrows():
      e_val = str(r.get("Email", "")).strip()
      if e_val:
        email_final = e_val
        break

  vignette_final = str(primary.get("Vignette", "")).strip()
  if not vignette_final:
    for _, r in others.iterrows():
      v_val = str(r.get("Vignette", "")).strip()
      if v_val:
        vignette_final = v_val
        break

  date_heure_actuelle = datetime.now(ZoneInfo("Europe/Paris")).strftime(
      "%d/%m/%Y à %H:%M"
  )
  fusion_note = (
      f"Fusion manuelle le {date_heure_actuelle} avec fiche(s)"
      f" #{', #'.join(str(x) for x in others['ID_Int'].tolist())}."
  )
  if merged_comment:
    merged_comment = f"{merged_comment}\n[{fusion_note}]"
  else:
    merged_comment = f"[{fusion_note}]"

  # Mise à jour de la fiche principale (la plus récente)
  target_id = int(primary["ID_Int"])
  mask_target = df_work["ID_Int"] == target_id
  df_work.loc[mask_target, "Conseiller"] = conseiller_final
  df_work.loc[mask_target, "Statut"] = statut_final
  df_work.loc[mask_target, "Téléphone"] = tel_final
  df_work.loc[mask_target, "Email"] = email_final
  df_work.loc[mask_target, "Vignette"] = vignette_final
  df_work.loc[mask_target, "Commentaires"] = merged_comment
  df_work.loc[mask_target, "Dernière action"] = date_heure_actuelle

  # Suppression des fiches doublons fusionnées
  ids_to_remove = [int(x) for x in others["ID_Int"].tolist()]
  df_final = df_work[~df_work["ID_Int"].isin(ids_to_remove)].copy()

  for col in COLUMNS_SCHEMA:
    if col not in df_final.columns:
      df_final[col] = ""

  df_final = df_final[COLUMNS_SCHEMA].sort_values(
      by="ID", ascending=False
  ).reset_index(drop=True)

  worksheet.clear()
  worksheet.update(
      [df_final.columns.values.tolist()] + df_final.fillna("").values.tolist()
  )
  return target_id, ids_to_remove


def run_scraper_integrated(worksheet, max_pages=40):
  headers = {
      "User-Agent": (
          "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML,"
          " like Gecko) Chrome/122.0.0.0 Safari/537.36"
      ),
      "Accept-Language": "fr-FR,fr;q=0.9",
  }

  try:
    data = worksheet.get_all_records()
  except Exception:
    data = []

  db_df = pd.DataFrame(data) if data else pd.DataFrame(columns=COLUMNS_SCHEMA)

  scraped_items = []
  progres_bar = st.progress(0)
  status_text = st.empty()

  for page in range(1, max_pages + 1):
    status_text.text(f"Scraping AutoScout24 - Page {page} sur {max_pages}...")
    progres_bar.progress(page / max_pages)
    page_url = f"{BASE_URL}&page={page}"
    try:
      response = requests.get(page_url, headers=headers, timeout=10)
      if response.status_code != 200:
        continue
      soup = BeautifulSoup(response.text, "html.parser")
      articles = soup.find_all("article")
      if not articles:
        continue

      for article in articles:
        title_elem = article.find("h2")
        titre = title_elem.text.strip() if title_elem else "Vehicule"

        lien = ""
        for a_tag in article.find_all("a", href=True):
          href = a_tag["href"]
          if (
              "-" in href
              or "/offres/" in href
              or "/offers/" in href
              or "/nr/" in href
          ):
            if not href.startswith("javascript"):
              lien = href
              break

        if lien:
          if lien.startswith("/"):
            lien = f"https://www.autoscout24.be{lien}"
          elif not lien.startswith("http"):
            lien = f"https://www.autoscout24.be/{lien}"

        vignette_art = ""
        img_elem = article.find("img", src=True)
        if img_elem and str(img_elem["src"]).startswith("http"):
          vignette_art = str(img_elem["src"]).strip()

        full_text = article.get_text(separator=" | ")
        prix = "N/C"
        for part in full_text.split("|"):
          part_clean = part.strip()
          if "€" in part_clean and len(part_clean) < 15:
            cleaned_p = re.sub(r"[^\d]", "", part_clean)
            if cleaned_p:
              prix = cleaned_p
            break

        km = "N/C"
        for part in full_text.split("|"):
          part_clean = part.strip()
          if (
              "km" in part_clean
              and ("/" not in part_clean)
              and len(part_clean) < 12
          ):
            cleaned_km = re.sub(r"[^\d]", "", part_clean)
            if cleaned_km:
              km = cleaned_km
            break

        annee = "N/C"
        for part in full_text.split("|"):
          part_clean = part.strip()
          if ("/" in part_clean and len(part_clean) <= 7) or (
              part_clean.isdigit()
              and len(part_clean) == 4
              and part_clean.startswith("20")
          ):
            annee = part_clean.split("/")[-1]
            break

        if titre != "Vehicule":
          scraped_items.append({
              "Titre": titre,
              "Année": annee,
              "KM": km,
              "Prix": prix,
              "Ville": "Belgique (Zone frontalière)",
              "Téléphone": "Voir sur l'annonce",
              "Lien": lien,
              "Vignette": vignette_art,
              "Page": page,
          })
    except Exception:
      continue

  status_text.text("Fusion intelligente anti-doublons...")
  scraped_df = pd.DataFrame(scraped_items)

  if not db_df.empty:
    db_df["Key"] = (
        db_df["Titre"].apply(clean_text_key)
        + "_"
        + db_df["Année"].astype(str).str.strip()
        + "_"
        + db_df["KM"].astype(str).str.strip()
    )
  else:
    db_df = pd.DataFrame(columns=COLUMNS_SCHEMA + ["Key"])

  if not scraped_df.empty:
    scraped_df["Key"] = (
        scraped_df["Titre"].apply(clean_text_key)
        + "_"
        + scraped_df["Année"].astype(str).str.strip()
        + "_"
        + scraped_df["KM"].astype(str).str.strip()
    )

  consolidated_rows = {}

  if not db_df.empty:
    for _, row in db_df.iterrows():
      key = row["Key"]
      consolidated_rows[key] = row.to_dict()

  if not scraped_df.empty:
    for _, row in scraped_df.iterrows():
      key = row["Key"]
      scraped_dict = row.to_dict()

      if key in consolidated_rows:
        existing = consolidated_rows[key]
        existing["Page"] = scraped_dict["Page"]
        if str(scraped_dict.get("Prix", "")) not in ["", "N/C"]:
          existing["Prix"] = scraped_dict["Prix"]
        if str(scraped_dict.get("Lien", "")).startswith("http"):
          existing["Lien"] = scraped_dict["Lien"]
        if str(scraped_dict.get("Vignette", "")).startswith("http"):
          existing["Vignette"] = scraped_dict["Vignette"]
      else:
        consolidated_rows[key] = {
            "ID": 0,
            "Titre": scraped_dict["Titre"],
            "Année": scraped_dict["Année"],
            "KM": scraped_dict["KM"],
            "Prix": scraped_dict["Prix"],
            "Ville": scraped_dict["Ville"],
            "Téléphone": scraped_dict["Téléphone"],
            "Email": "",
            "Lien": scraped_dict["Lien"],
            "Vignette": scraped_dict.get("Vignette", ""),
            "Page": int(scraped_dict["Page"]),
            "Statut": "",
            "Conseiller": "",
            "Dernière action": "",
            "Commentaires": "",
            "Key": key,
        }

  db_consolidated_df = pd.DataFrame(list(consolidated_rows.values()))

  if not db_consolidated_df.empty:
    if "ID" in db_consolidated_df.columns:
      db_consolidated_df["ID"] = pd.to_numeric(
          db_consolidated_df["ID"], errors="coerce"
      ).fillna(0)
      max_existing_id = int(db_consolidated_df["ID"].max())
    else:
      max_existing_id = 0

    for idx, row in db_consolidated_df.iterrows():
      if row["ID"] == 0:
        max_existing_id += 1
        db_consolidated_df.at[idx, "ID"] = max_existing_id

    final_df = db_consolidated_df.drop(columns=["Key"], errors="ignore")

    for col in COLUMNS_SCHEMA:
      if col not in final_df.columns:
        final_df[col] = ""

    final_df = final_df[COLUMNS_SCHEMA]
    final_df = final_df.sort_values(by="ID", ascending=False).reset_index(
        drop=True
    )

    worksheet.clear()
    worksheet.update(
        [final_df.columns.values.tolist()] + final_df.fillna("").values.tolist()
    )

  progres_bar.empty()
  status_text.empty()


worksheet = get_google_sheet()
if worksheet is None:
  st.error(
      "Impossible de se connecter à Google Sheets. Vérifie tes secrets dans"
      " Streamlit."
  )
  st.stop()


# --- 1. SYNCHRONISATION & IMPORT UNITAIRE PAR URL ---
st.markdown("---")
col_sync1, col_sync2 = st.columns([1.2, 2.8])

with col_sync1:
  st.markdown("**🔄 Synchronisation AutoScout24**")
  if st.button("🚀 Lancer le Scraper (40 Pages)", use_container_width=True):
    with st.spinner("🚀 Scraping et fusion intelligente anti-doublons..."):
      try:
        run_scraper_integrated(worksheet, max_pages=40)
        st.cache_data.clear()
        st.success("✨ Doublons fusionnés et base mise à jour !")
        st.rerun()
      except Exception as e:
        st.error(f"Erreur lors du scraping : {e}")
  st.caption(
      "Actualise les annonces AutoScout24 de la recherche et fusionne les"
      " doublons."
  )

with col_sync2:
  st.markdown(
      "**➕ Importer une annonce manuellement (AutoScout24 ou 2ememain.be)**"
  )
  with st.form(key="form_import_url", clear_on_submit=True):
    u_col1, u_col2 = st.columns([3, 1])
    with u_col1:
      url_manuelle = st.text_input(
          "URL de l'annonce",
          placeholder=(
              "https://www.2ememain.be/v/autos/... ou"
              " https://www.autoscout24.be/fr/offres/..."
          ),
          label_visibility="collapsed",
      )
    with u_col2:
      btn_import_url = st.form_submit_button(
          "📥 Ajouter l'annonce", use_container_width=True
      )

    if btn_import_url:
      if not url_manuelle.strip():
        st.warning("Veuillez coller une URL valide avant de valider.")
      else:
        with st.spinner("Extraction des infos et de la vignette..."):
          try:
            fiche_id, is_new = add_single_url_to_sheet(
                worksheet, url_manuelle.strip()
            )
            st.cache_data.clear()
            st.session_state.active_id = fiche_id
            if is_new:
              st.success(f"✅ Fiche #{fiche_id} créée et ouverte ci-dessous !")
            else:
              st.info(
                  f"ℹ️ Annonce déjà présente en base : fiche #{fiche_id} mise"
                  " à jour et ouverte !"
              )
            st.rerun()
          except Exception as e:
            st.error(f"Erreur lors de l'importation : {e}")

st.markdown("---")


@st.cache_data(ttl=60)
def load_data_from_sheet():
  try:
    data = worksheet.get_all_records()
    df_loaded = pd.DataFrame(data) if data else pd.DataFrame()
    for c in COLUMNS_SCHEMA:
      if c not in df_loaded.columns:
        df_loaded[c] = ""
    return df_loaded[COLUMNS_SCHEMA]
  except Exception:
    return pd.DataFrame()


df = load_data_from_sheet()

if df.empty:
  st.warning(
      "⚠️ La base de données est vide. Veuillez lancer le scraper ou importer"
      " une annonce via URL ci-dessus."
  )
else:
  df["Page"] = (
      pd.to_numeric(df["Page"], errors="coerce").fillna(1).astype(int)
      if "Page" in df.columns
      else 1
  )

  for col in [
      "Statut",
      "Conseiller",
      "Dernière action",
      "Commentaires",
      "Téléphone",
      "Email",
      "Lien",
      "Vignette",
      "Titre",
      "Ville",
  ]:
    if col in df.columns:
      df[col] = (
          df[col].fillna("").astype(str).replace("nan", "").replace("<NA>", "")
      )

  # TRI INTELLIGENT : NON TRAITÉES EN PREMIER, TRAITÉES EN FIN DE LISTE
  df["Est_Traitee"] = df["Conseiller"].apply(
      lambda x: 0 if str(x).strip() in ["", "nan", "<NA>", "-"] else 1
  )
  df = df.sort_values(by=["Est_Traitee", "ID"], ascending=[True, False]).drop(
      columns=["Est_Traitee"], errors="ignore"
  )

  all_ids_int = [int(i) for i in df["ID"].tolist()]

  if (
      "active_id" not in st.session_state
      or st.session_state.active_id not in all_ids_int
  ):
    st.session_state.active_id = all_ids_int[0] if all_ids_int else 1

  # --- 2. FICHE PROSPECT DÉTAILLÉE ---
  st.subheader("✏️ Fiche Prospect Détaillée")

  selected_id = st.selectbox(
      "Sélectionner une fiche à consulter / modifier (par ID)",
      all_ids_int,
      index=all_ids_int.index(st.session_state.active_id),
      format_func=lambda x: (
          f"ID #{x} - {df[df['ID'].astype(int) == x]['Titre'].values[0]}"
          f" ({df[df['ID'].astype(int) == x]['Prix'].values[0]} €)"
      ),
  )
  st.session_state.active_id = selected_id

  row_data = df[df["ID"].astype(int) == selected_id].iloc[0]

  col_img, col_info1, col_info2 = st.columns([1, 2, 1.2])

  with col_img:
    vignette_url = str(row_data.get("Vignette", "")).strip()
    if vignette_url.startswith("http"):
      try:
        st.image(
            vignette_url,
            caption=f"Fiche #{selected_id}",
            use_container_width=True,
        )
      except Exception:
        st.caption("🖼️ Aperçu indisponible")
    else:
      st.caption("🖼️ Aucune vignette")

  with col_info1:
    st.markdown(f"**Véhicule :** {row_data['Titre']} ({row_data['Année']})")
    st.markdown(f"**Prix :** {row_data['Prix']} € | **KM :** {row_data['KM']} km")
    st.markdown(f"**Ville :** {row_data['Ville']}")

    derniere_action_actuelle = str(row_data.get("Dernière action", "")).strip()
    conseiller_actuel = str(row_data.get("Conseiller", "")).strip()
    if derniere_action_actuelle:
      st.info(
          f"🕒 Modifié le **{derniere_action_actuelle}**"
          + (f" par **{conseiller_actuel}**" if conseiller_actuel else "")
      )

  with col_info2:
    raw_link = str(row_data.get("Lien", "")).strip()
    if raw_link.startswith("/"):
      raw_link = f"https://www.autoscout24.be{raw_link}"

    has_link = raw_link.startswith("http://") or raw_link.startswith("https://")

    if has_link:
      btn_label = (
          "🔗 Ouvrir l'annonce sur 2ememain.be"
          if (
              "2ememain.be" in raw_link.lower()
              or "2dehands.be" in raw_link.lower()
          )
          else "🔗 Ouvrir l'annonce sur AutoScout24"
      )
      st.link_button(btn_label, raw_link, use_container_width=True)
    else:
      raw_title = str(row_data["Titre"])
      clean_query_text = re.sub(r"[^a-zA-Z0-9\s]", "", raw_title)
      words = clean_query_text.split()
      model_query = " ".join(words[:2]) if len(words) >= 2 else clean_query_text
      target_page = int(row_data["Page"])

      safe_query = urllib.parse.quote(model_query)
      fallback_url = (
          f"https://www.autoscout24.be/fr/lst?q={safe_query}&page={target_page}"
          "&fregfrom=2005&custtype=P&cy=B&damaged_listing=exclude&desc=1&kmto=200000"
          "&pe_category=1%2C2%2C3&powertype=kw&sort=age&ustate=N%2CU&zipr=20&atype=C&zip=59223&lat=50.7536&lon=3.12028"
      )
      st.link_button(
          f"🔍 Voir l'annonce sur AutoScout24 (Page {target_page})",
          fallback_url,
          use_container_width=True,
      )

  # Formulaire de modification de la fiche
  with st.form(key=f"form_prospect_{selected_id}"):
    f_col1, f_col2, f_col3, f_col4 = st.columns(4)

    with f_col1:
      current_tel = str(row_data.get("Téléphone", "")).strip()
      default_tel = (
          "+32 " if current_tel in ["", "Voir sur l'annonce"] else current_tel
      )
      nouveau_telephone = st.text_input(
          "📞 Téléphone / WhatsApp", value=default_tel
      )

    with f_col2:
      current_email = str(row_data.get("Email", "")).strip()
      nouvel_email = st.text_input(
          "📧 Adresse e-mail",
          value=current_email,
          placeholder="client@exemple.be",
      )

    with f_col3:
      conseillers_possibles = ["", "Ludo", "Elias", "Charliy", "Théo"]
      index_conseiller = (
          conseillers_possibles.index(conseiller_actuel)
          if conseiller_actuel in conseillers_possibles
          else 0
      )
      nouveau_conseiller = st.selectbox(
          "👤 Conseiller en charge",
          conseillers_possibles,
          index=index_conseiller,
      )

    with f_col4:
      statuts_possibles = [
          "",
          "Appel / répondeur",
          "Injoignable Tel",
          "Message via site",
          "Message WhatsApp",
          "Refus",
          "Non francophone",
          "Non conforme",
          "Annonce KO / Indisponible",
          "Mandat OK",
      ]
      current_statut = str(row_data.get("Statut", "")).strip()
      index_statut = (
          statuts_possibles.index(current_statut)
          if current_statut in statuts_possibles
          else 0
      )
      nouveau_statut = st.selectbox(
          "Statut de l'appel", statuts_possibles, index=index_statut
      )

    l_col1, l_col2 = st.columns(2)
    with l_col1:
      nouveau_lien = st.text_input(
          "🔗 Lien direct vers l'annonce (modifiable)", value=raw_link
      )
    with l_col2:
      nouvelle_vignette = st.text_input(
          "🖼️ URL de la vignette photo (modifiable)",
          value=vignette_url,
          placeholder="https://...",
      )

    current_comment = (
        str(row_data["Commentaires"])
        if pd.notna(row_data["Commentaires"])
        else ""
    )
    nouveau_commentaire = st.text_area(
        "Commentaire d'appel", value=current_comment
    )

    submit_button = st.form_submit_button(
        "💾 Enregistrer les modifications", use_container_width=True
    )

    if submit_button:
      date_heure_actuelle = datetime.now(ZoneInfo("Europe/Paris")).strftime(
          "%d/%m/%Y à %H:%M"
      )

      df.loc[df["ID"].astype(int) == selected_id, "Téléphone"] = str(
          nouveau_telephone
      )
      df.loc[df["ID"].astype(int) == selected_id, "Email"] = str(
          nouvel_email
      ).strip()
      df.loc[df["ID"].astype(int) == selected_id, "Lien"] = str(nouveau_lien)
      df.loc[df["ID"].astype(int) == selected_id, "Vignette"] = str(
          nouvelle_vignette
      ).strip()
      df.loc[df["ID"].astype(int) == selected_id, "Conseiller"] = str(
          nouveau_conseiller
      )
      df.loc[df["ID"].astype(int) == selected_id, "Statut"] = str(
          nouveau_statut
      )
      df.loc[df["ID"].astype(int) == selected_id, "Commentaires"] = str(
          nouveau_commentaire
      )
      df.loc[df["ID"].astype(int) == selected_id, "Dernière action"] = (
          date_heure_actuelle
      )

      df_save = df[COLUMNS_SCHEMA].copy()
      worksheet.clear()
      lignes_maj = [df_save.columns.values.tolist()] + df_save.values.tolist()
      worksheet.update(lignes_maj)
      st.cache_data.clear()

      st.success(
          f"Modifications enregistrées le {date_heure_actuelle} avec succès !"
      )
      st.rerun()

  st.markdown("---")

  # --- 3. MOTEUR DE RECHERCHE AVANCÉ & FILTRES MULTICRITÈRES ---
  st.subheader("🔍 Filtres & Recherche Avancée")

  with st.expander("🛠️ Affiner les critères de recherche", expanded=True):
    fc1, fc2 = st.columns(2)

    with fc1:
      tous_conseillers = ["Tous"] + sorted(
          list(
              set(
                  df["Conseiller"]
                  .astype(str)
                  .str.strip()
                  .replace("", "Non assigné")
                  .tolist()
              )
          )
      )
      filtre_conseiller = st.selectbox(
          "👤 Conseiller", tous_conseillers, index=0
      )

    with fc2:
      tous_statuts = ["Tous"] + statuts_possibles[1:]
      filtre_statut = st.selectbox("📋 Statut d'appel", tous_statuts, index=0)

    fc3, fc4, fc5 = st.columns(3)

    with fc3:
      recherche_texte = st.text_input(
          "🔤 Mot-clé libre (Titre, Email, Ville, 2ememain...)", ""
      )

    with fc4:
      recherche_telephone = st.text_input(
          "📞 Recherche Téléphone", "", placeholder="Ex: 0475 ou +32..."
      )

    with fc5:

      def clean_price_val(val):
        try:
          cleaned = re.sub(r"[^\d]", "", str(val))
          return int(cleaned) if cleaned else -1
        except Exception:
          return -1

      prix_numeriques = df["Prix"].apply(clean_price_val)
      valid_prices = prix_numeriques[prix_numeriques != -1]

      min_p_db = int(valid_prices.min()) if not valid_prices.empty else 0
      max_p_db = int(valid_prices.max()) if not valid_prices.empty else 50000

      filtre_prix = st.slider(
          "💶 Fourchette de prix (€)",
          min_value=0,
          max_value=max(100000, max_p_db),
          value=(0, max(100000, max_p_db)),
          step=500,
      )

  df_filtered = df.copy()

  if filtre_conseiller != "Tous":
    if filtre_conseiller == "Non assigné":
      df_filtered = df_filtered[
          df_filtered["Conseiller"]
          .astype(str)
          .str.strip()
          .isin(["", "nan", "<NA>", "-"])
      ]
    else:
      df_filtered = df_filtered[df_filtered["Conseiller"] == filtre_conseiller]

  if filtre_statut != "Tous":
    df_filtered = df_filtered[df_filtered["Statut"] == filtre_statut]

  if recherche_texte.strip():
    q = recherche_texte.strip()
    df_filtered = df_filtered[
        df_filtered.astype(str)
        .apply(lambda x: x.str.contains(q, case=False))
        .any(axis=1)
    ]

  if recherche_telephone.strip():
    q_tel = recherche_telephone.strip()
    df_filtered["Téléphone"] = df_filtered["Téléphone"].fillna("").astype(str)
    df_filtered = df_filtered[
        df_filtered["Téléphone"].str.contains(q_tel, case=False, na=False)
    ]

  df_filtered["Prix_Num"] = df_filtered["Prix"].apply(clean_price_val)
  df_filtered = df_filtered[
      (df_filtered["Prix_Num"] == -1)
      | (
          (df_filtered["Prix_Num"] >= filtre_prix[0])
          & (df_filtered["Prix_Num"] <= filtre_prix[1])
      )
  ]
  df_filtered = df_filtered.drop(columns=["Prix_Num"], errors="ignore")

  if "page_tableau" not in st.session_state:
    st.session_state.page_tableau = 1

  st.subheader(
      f"📋 Liste filtrée des annonces ({len(df_filtered)} résultats trouvés)"
  )

  # --- FUSION MANUELLE DES ANNONCES SIMILAIRES ---
  with st.expander(
      "🔀 Fusion manuelle des annonces similaires (cocher les fiches puis"
      " fusionner)",
      expanded=False,
  ):
    st.caption(
        "Sélectionnez plusieurs fiches correspondant au même véhicule : la"
        " fiche la plus récente (ID le plus élevé) conserve son prix, son"
        " kilométrage, son lien et sa vignette, tandis que le conseiller,"
        " le statut et les commentaires sont cumulés."
    )
    options_fusion = {
        int(r["ID"]): (
            f"#{int(r['ID'])} | {r['Titre']} ({r['Année']}) - {r['KM']} km -"
            f" {r['Prix']} €"
            + (f" [{r['Conseiller']}]" if str(r["Conseiller"]).strip() else "")
        )
        for _, r in df_filtered.iterrows()
    }
    ids_selectionnes_fusion = st.multiselect(
        "Fiches à fusionner",
        options=list(options_fusion.keys()),
        format_func=lambda x: options_fusion.get(x, str(x)),
    )
    if st.button(
        "🔀 Fusionner les fiches sélectionnées",
        disabled=len(ids_selectionnes_fusion) < 2,
    ):
      with st.spinner("Fusion des fiches et mise à jour de Google Sheets..."):
        try:
          kept_id, removed_ids = merge_selected_leads(
              worksheet, df, ids_selectionnes_fusion
          )
          st.cache_data.clear()
          st.session_state.active_id = kept_id
          st.success(
              f"✅ Fiche #{kept_id} mise à jour et consolidée (fiche(s)"
              f" #{', #'.join(str(i) for i in removed_ids)} fusionnée(s))."
          )
          st.rerun()
        except Exception as e:
          st.error(f"Erreur lors de la fusion : {e}")

  items_par_page = 15
  total_lignes = len(df_filtered)
  total_pages = max(1, (total_lignes + items_par_page - 1) // items_par_page)

  if st.session_state.page_tableau > total_pages:
    st.session_state.page_tableau = total_pages

  col_fl1, col_fl2, col_fl3 = st.columns([1, 2, 1])
  with col_fl1:
    if st.button("⬅️ Précédent", use_container_width=True):
      if st.session_state.page_tableau > 1:
        st.session_state.page_tableau -= 1
        st.rerun()
  with col_fl2:
    st.markdown(
        f"<h4 style='text-align: center; margin: 0;'>Page"
        f" {st.session_state.page_tableau} / {total_pages} (Annonces"
        f" {(st.session_state.page_tableau-1)*items_par_page + 1} à"
        f" {min(st.session_state.page_tableau*items_par_page, total_lignes)}"
        f" sur {total_lignes})</h4>",
        unsafe_allow_html=True,
    )
  with col_fl3:
    if st.button("Suivant ➡️", use_container_width=True):
      if st.session_state.page_tableau < total_pages:
        st.session_state.page_tableau += 1
        st.rerun()

  debut_idx = (st.session_state.page_tableau - 1) * items_par_page
  fin_idx = min(debut_idx + items_par_page, total_lignes)
  df_page = df_filtered.iloc[debut_idx:fin_idx].copy()

  h_id, h_titre, h_annee, h_km, h_prix, h_statut, h_cons, h_act = st.columns(
      [0.6, 3.2, 0.8, 1, 1, 1.4, 1.1, 0.8]
  )
  with h_id:
    st.markdown("**ID**")
  with h_titre:
    st.markdown("**Titre**")
  with h_annee:
    st.markdown("**Année**")
  with h_km:
    st.markdown("**KM**")
  with h_prix:
    st.markdown("**Prix**")
  with h_statut:
    st.markdown("**Statut**")
  with h_cons:
    st.markdown("**Conseiller**")
  with h_act:
    st.markdown("**Ouvrir**")

  st.markdown("---")

  if df_page.empty:
    st.info("Aucune annonce ne correspond aux filtres sélectionnés.")
  else:
    for _, row in df_page.iterrows():
      vid = int(row["ID"])
      c_id, c_titre, c_annee, c_km, c_prix, c_statut, c_cons, c_act = (
          st.columns([0.6, 3.2, 0.8, 1, 1, 1.4, 1.1, 0.8])
      )

      with c_id:
        st.markdown(f"**#{vid}**")
      with c_titre:
        badge_img = " 🖼️" if str(row.get("Vignette", "")).strip() else ""
        st.markdown(f"🚗 {row['Titre']}{badge_img}")
      with c_annee:
        st.markdown(f"{row['Année']}")
      with c_km:
        st.markdown(f"{row['KM']} km")
      with c_prix:
        st.markdown(f"**{row['Prix']} €**")
      with c_statut:
        statut_txt = row["Statut"] if row["Statut"] else "Non contacté"
        st.markdown(f"*{statut_txt}*")
      with c_cons:
        cons_txt = row["Conseiller"] if row["Conseiller"] else "-"
        st.markdown(f"👤 {cons_txt}")
      with c_act:
        if st.button("👁️", key=f"btn_open_filter_{vid}"):
          st.session_state.active_id = vid
          st.rerun()

  # --- 4. TOUT EN BAS : RAPPORT DE PROSPECTION ET EXPORTATION PDF ---
  st.markdown("---")


  def parse_french_date(date_str):
    """Extrait la date sous forme datetime.date depuis le format 'DD/MM/YYYY à HH:MM'."""
    if not date_str or not isinstance(date_str, str):
      return None
    try:
      clean_date = date_str.split(" à ")[0].strip()
      return datetime.strptime(clean_date, "%d/%m/%Y").date()
    except Exception:
      return None


  def generate_pdf_report(df_to_export, date_debut, date_fin, selected_cons):
    """Génère un document PDF avec 1 fiche de prospect complète par page."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        rightMargin=36,
        leftMargin=36,
        topMargin=36,
        bottomMargin=36,
    )
    styles = getSampleStyleSheet()

    title_style = ParagraphStyle(
        "DocTitle",
        parent=styles["Heading1"],
        fontSize=20,
        leading=24,
        textColor=colors.HexColor("#1E3A8A"),
        spaceAfter=10,
    )
    sub_style = ParagraphStyle(
        "SubTitle",
        parent=styles["Normal"],
        fontSize=11,
        textColor=colors.HexColor("#4B5563"),
        spaceAfter=15,
    )
    header_style = ParagraphStyle(
        "CardHeader",
        parent=styles["Heading2"],
        fontSize=14,
        leading=18,
        textColor=colors.HexColor("#1E3A8A"),
        spaceAfter=8,
    )
    body_bold = ParagraphStyle(
        "BodyBold",
        parent=styles["Normal"],
        fontSize=10,
        leading=14,
        fontName="Helvetica-Bold",
    )
    body_normal = ParagraphStyle(
        "BodyNormal", parent=styles["Normal"], fontSize=10, leading=14
    )

    story = []

    story.append(Paragraph("🚗 AGENCE SWITCH AUTO - RONCQ", title_style))
    period_txt = (
        f"Période du {date_debut.strftime('%d/%m/%Y')} au"
        f" {date_fin.strftime('%d/%m/%Y')}"
    )
    cons_txt = (
        f" | Conseiller : {selected_cons}"
        if selected_cons != "Tous les conseillers"
        else " | Tous les conseillers"
    )
    story.append(
        Paragraph(
            f"<b>Rapport de Prospection PDF</b> - {period_txt}{cons_txt}<br/>Nombre"
            f" de fiches traitées : <b>{len(df_to_export)}</b>",
            sub_style,
        )
    )
    story.append(
        HRFlowable(
            width="100%",
            thickness=1.5,
            color=colors.HexColor("#1E3A8A"),
            spaceAfter=20,
        )
    )

    first_card = True

    for _, row in df_to_export.iterrows():
      if not first_card:
        story.append(PageBreak())
      else:
        first_card = False

      story.append(
          Paragraph(
              f"FICHE PROSPECT #{row['ID']} - {row['Titre']}", header_style
          )
      )
      story.append(
          HRFlowable(
              width="100%",
              thickness=0.5,
              color=colors.HexColor("#CBD5E1"),
              spaceAfter=12,
          )
      )

      data_vehicule = [
          [
              Paragraph("Prix :", body_bold),
              Paragraph(f"{row['Prix']} €", body_normal),
              Paragraph("Année :", body_bold),
              Paragraph(f"{row['Année']}", body_normal),
          ],
          [
              Paragraph("Kilométrage :", body_bold),
              Paragraph(f"{row['KM']} km", body_normal),
              Paragraph("Ville :", body_bold),
              Paragraph(f"{row['Ville']}", body_normal),
          ],
      ]
      t_vehicule = Table(data_vehicule, colWidths=[100, 160, 100, 160])
      t_vehicule.setStyle(
          TableStyle([
              (
                  "BACKGROUND",
                  (0, 0),
                  (-1, -1),
                  colors.HexColor("#F8FAFC"),
              ),
              ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#E2E8F0")),
              ("PADDING", (0, 0), (-1, -1), 6),
          ])
      )
      story.append(t_vehicule)
      story.append(Spacer(1, 15))

      data_prospe = [
          [
              Paragraph("Conseiller :", body_bold),
              Paragraph(f"{row['Conseiller'] or '-'}", body_normal),
          ],
          [
              Paragraph("Statut d'appel :", body_bold),
              Paragraph(f"{row['Statut'] or 'Non spécifié'}", body_normal),
          ],
          [
              Paragraph("Téléphone / WhatsApp :", body_bold),
              Paragraph(f"{row['Téléphone'] or '-'}", body_normal),
          ],
          [
              Paragraph("Adresse e-mail :", body_bold),
              Paragraph(f"{row.get('Email', '') or '-'}", body_normal),
          ],
          [
              Paragraph("Dernière action :", body_bold),
              Paragraph(f"{row['Dernière action'] or '-'}", body_normal),
          ],
          [
              Paragraph("Lien de l'annonce :", body_bold),
              Paragraph(
                  f"<font color='blue'><u>{row['Lien']}</u></font>"
                  if row["Lien"]
                  else "-",
                  body_normal,
              ),
          ],
      ]
      t_prospe = Table(data_prospe, colWidths=[150, 370])
      t_prospe.setStyle(
          TableStyle([
              ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
              ("PADDING", (0, 0), (-1, -1), 6),
              ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#F1F5F9")),
          ])
      )
      story.append(t_prospe)
      story.append(Spacer(1, 15))

      story.append(
          Paragraph("<b>Commentaires d'appel / Historique :</b>", body_bold)
      )
      story.append(Spacer(1, 5))
      comment_txt = (
          row["Commentaires"]
          if str(row["Commentaires"]).strip()
          else "Aucun commentaire saisi."
      )

      data_comm = [[Paragraph(comment_txt.replace("\n", "<br/>"), body_normal)]]
      t_comm = Table(data_comm, colWidths=[520])
      t_comm.setStyle(
          TableStyle([
              ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#FFFBEB")),
              ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#FDE68A")),
              ("PADDING", (0, 0), (-1, -1), 10),
          ])
      )
      story.append(t_comm)

    doc.build(story)
    buffer.seek(0)
    return buffer


  with st.expander(
      "📊 Rapport & Exportation PDF des fiches traitées", expanded=False
  ):
    st.markdown(
        "Extrayez les fiches ayant un traçage sous forme de **fiches PDF"
        " individuelles** (1 fiche par page)."
    )

    c_pdf1, c_pdf2, c_pdf3 = st.columns(3)

    today = datetime.now(ZoneInfo("Europe/Paris")).date()
    default_start = today.replace(day=1)

    with c_pdf1:
      date_debut = st.date_input("Date de début", value=default_start)
    with c_pdf2:
      date_fin = st.date_input("Date de fin", value=today)
    with c_pdf3:
      liste_conseillers = [
          "Tous les conseillers",
          "Ludo",
          "Elias",
          "Charliy",
          "Théo",
      ]
      selected_cons = st.selectbox("Filtrer par conseiller", liste_conseillers)

    df["Parsed_Date"] = df["Dernière action"].apply(parse_french_date)

    df_pdf = df[
        (df["Parsed_Date"].notna())
        | (df["Conseiller"].str.strip() != "")
        | (df["Statut"].str.strip() != "")
        | (df["Commentaires"].str.strip() != "")
    ].copy()

    if date_debut and date_fin:
      df_pdf = df_pdf[
          (df_pdf["Parsed_Date"].isna())
          | (
              (df_pdf["Parsed_Date"] >= date_debut)
              & (df_pdf["Parsed_Date"] <= date_fin)
          )
      ]

    if selected_cons != "Tous les conseillers":
      df_pdf = df_pdf[df_pdf["Conseiller"] == selected_cons]

    if df_pdf.empty:
      st.warning(
          "Aucune fiche traitée ne correspond aux critères sélectionnés."
      )
    else:
      st.info(
          f"📌 **{len(df_pdf)} fiches** prêtes pour la génération du rapport"
          " PDF."
      )

      pdf_buffer = generate_pdf_report(
          df_pdf, date_debut, date_fin, selected_cons
      )

      filename = (
          f"rapport_prospection_{date_debut.strftime('%Y%m%d')}_{date_fin.strftime('%Y%m%d')}.pdf"
      )

      st.download_button(
          label="📥 Télécharger le Rapport PDF complet",
          data=pdf_buffer,
          file_name=filename,
          mime="application/pdf",
          use_container_width=True,
      )

import re
import pandas as pd
import pdfplumber
import streamlit as st
from sqlalchemy import text

st.set_page_config(page_title="Control de Inventario", page_icon="📦", layout="wide")

# --- 1. CONTROL DE ACCESO (LOGIN) ---
if "autenticado" not in st.session_state:
    st.session_state.autenticado = False

PASSWORD_ADMIN = "admin123"

def verificar_password():
    if st.session_state["input_pass"] == PASSWORD_ADMIN:
        st.session_state.autenticado = True
        del st.session_state["input_pass"]
    else:
        st.error("❌ Contraseña incorrecta. Intentá de nuevo.")

if not st.session_state.autenticado:
    st.title("🔒 ECONOMATO",)
    st.text_input("Contraseña:", width=150, type="password", key="input_pass", on_change=verificar_password)
    st.button("Ingresar", on_click=verificar_password)
    st.stop()  # Detiene la ejecución acá si no está autenticado

# --- CONEXIÓN A BASE DE DATOS ---
conn = st.connection("postgresql", type="sql")

# --- 2. MENÚ LATERAL ---
st.sidebar.title("📦 Inventario")
st.sidebar.success("Sesión Admin activa")
opcion = st.sidebar.radio(
    "Navegación:",
    ["📄 Cargar Orden de Compra (PDF)", "📊 Stock Actual"]
)

if st.sidebar.button("Cerrar sesión"):
    st.session_state.autenticado = False
    st.rerun()

# --- FUNCIÓN EXTRACTORA DE PDF (SIU-DIAGUITA) ---
def parsear_numero_ar(valor_str):
    """Convierte '4.000,00' en 4000"""
    limpio = str(valor_str).replace("$", "").replace(".", "").replace(",", ".").strip()
    return int(float(limpio))

def extraer_datos_oc(archivo_pdf):
    items = []
    numero_oc = "S/N"

    with pdfplumber.open(archivo_pdf) as pdf:
        for i, pagina in enumerate(pdf.pages):
            texto = pagina.extract_text() or ""
            
            # Buscamos el Nro de Orden de Compra en la primera página
            if i == 0:
                match_oc = re.search(r"Nro orden de compra:\s*([^\s\n]+)", texto)
                if match_oc:
                    numero_oc = match_oc.group(1).strip()

            # Extraemos las tablas de cada página
            tablas = pagina.extract_tables()
            for tabla in tablas:
                for fila in tabla:
                    # Verificamos que la fila tenga 5 columnas y empiece con un número de renglón
                    if fila and len(fila) >= 3 and fila[0] and fila[0].strip().isdigit():
                        renglon = fila[0].strip()
                        descripcion = fila[1].replace("\n", " ").strip()
                        try:
                            cantidad = parsear_numero_ar(fila[2])
                            items.append({
                                "Renglón": renglon,
                                "Descripción": descripcion,
                                "Cantidad": cantidad,
                                "Unidad": "unid"
                            })
                        except ValueError:
                            continue

    return numero_oc, pd.DataFrame(items)

# --- VISTA 1: CARGAR ORDEN DE COMPRA ---
if opcion == "📄 Cargar Orden de Compra (PDF)":
    st.title("📄 Carga Automática desde Orden de Compra")
    st.write("Subí el archivo PDF generado por SIU-Diaguita para extraer los artículos e impactar el stock.")

    # 1. Inicializamos un contador en session_state para resetear el uploader
    if "uploader_key" not in st.session_state:
        st.session_state.uploader_key = 0

    # Si venimos de una carga exitosa, mostramos el cartel de confirmación arriba y limpiamos la bandera
    if st.session_state.get("carga_exitosa"):
        st.success(st.session_state.carga_exitosa)
        del st.session_state["carga_exitosa"]

    # 2. Usamos la key dinámica en el file_uploader
    archivo_subido = st.file_uploader(
        "Seleccionar Orden de Compra (.pdf)", 
        type=["pdf"], 
        key=f"uploader_{st.session_state.uploader_key}"
    )

    if archivo_subido is not None:
        nro_oc, df_extraido = extraer_datos_oc(archivo_subido)

        if df_extraido.empty:
            st.warning("⚠️ No se encontraron artículos en las tablas del PDF.")
        else:
            st.info(f"📄 Orden de Compra detectada: **{nro_oc}** ({len(df_extraido)} ítems)")
            
            nro_oc_confirmado = st.text_input("Número de Orden de Compra:", value=nro_oc)
            st.subheader("Vista previa de artículos a ingresar (podés editar celdas antes de confirmar):")
            df_editado = st.data_editor(df_extraido, num_rows="dynamic", use_container_width=True)

            if st.button("💾 Confirmar e Ingresar al Stock", type="primary"):
                try:
                    with conn.session as s:
                        for _, fila in df_editado.iterrows():
                            desc = str(fila["Descripción"]).strip()
                            cant = int(fila["Cantidad"])
                            unid = str(fila["Unidad"]).strip()

                            res = s.execute(
                                text("SELECT id FROM articulos WHERE LOWER(descripcion) = LOWER(:desc)"),
                                {"desc": desc}
                            ).fetchone()

                            if res:
                                art_id = res[0]
                                s.execute(
                                    text("UPDATE articulos SET stock_actual = stock_actual + :cant, actualizado_en = CURRENT_TIMESTAMP WHERE id = :id"),
                                    {"cant": cant, "id": art_id}
                                )
                            else:
                                nuevo = s.execute(
                                    text("INSERT INTO articulos (descripcion, unidad, stock_actual) VALUES (:desc, :unid, :cant) RETURNING id"),
                                    {"desc": desc, "unid": unid, "cant": cant}
                                ).fetchone()
                                art_id = nuevo[0]

                            s.execute(
                                text("INSERT INTO ingresos_oc (numero_oc, articulo_id, cantidad) VALUES (:oc, :art_id, :cant)"),
                                {"oc": nro_oc_confirmado, "art_id": art_id, "cant": cant}
                            )
                        s.commit()

                    # 3. Guardamos el mensaje de éxito, cambiamos la key y recargamos la pantalla limpia
                    st.session_state.carga_exitosa = f"🎉 ¡Stock actualizado! Se ingresaron {len(df_editado)} ítems de la OC {nro_oc_confirmado}."
                    st.session_state.uploader_key += 1
                    st.rerun()

                except Exception as e:
                    st.error("❌ Error al guardar en la base de datos:")
                    st.code(str(e))

# --- VISTA 2: STOCK ACTUAL ---
elif opcion == "📊 Stock Actual":
    st.title("📊 Inventario Disponible")
    df_stock = conn.query("SELECT id, descripcion, unidad, stock_actual, actualizado_en FROM articulos ORDER BY descripcion;", ttl=0)
    st.dataframe(df_stock, use_container_width=True)

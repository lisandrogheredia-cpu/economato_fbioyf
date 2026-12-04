import re
import pandas as pd
import pdfplumber
import streamlit as st
from sqlalchemy import text

st.set_page_config(page_title="Economato - Control de Inventario", page_icon="📦", layout="wide")

# --- 1. CONTROL DE ACCESO (LOGIN) ---
# --- 1. CONTROL DE ACCESO (LOGIN) ---
if "autenticado" not in st.session_state:
    st.session_state.autenticado = False

PASSWORD_ADMIN = st.secrets["auth"]["admin_password"]

def verificar_password():
    clave_ingresada = st.session_state.get("input_pass", "")
    if clave_ingresada == PASSWORD_ADMIN:
        st.session_state.autenticado = True
        st.session_state["input_pass"] = ""
    else:
        st.error("❌ Contraseña incorrecta. Intentá de nuevo.")

if not st.session_state.autenticado:
    st.title("🔒 Acceso al Sistema de Economato")
    col1, _ = st.columns([1, 2])
    with col1:
        st.text_input("Contraseña:", type="password", key="input_pass", on_change=verificar_password)
        st.button("Ingresar", on_click=verificar_password)
    st.stop()


# --- CONEXIÓN A BASE DE DATOS ---
conn = st.connection("postgresql", type="sql")

# --- ESTILOS CSS PERSONALIZADOS PARA LA SIDEBAR ---
st.markdown("""
    <style>
        
        [data-testid="stSidebar"] {
            background: linear-gradient(180deg, #1E1B4B 0%, #312E81 100%);
            border-right: 1px solid #4338CA;
        }
        
        [data-testid="stSidebar"] * {
            color: #F8FAFC !important;
        }
        
        [data-testid="stSidebar"] div[role="radiogroup"] > label {
            background-color: rgba(255, 255, 255, 0.08);
            padding: 10px 14px;
            border-radius: 8px;
            margin-bottom: 6px;
            transition: all 0.2s ease;
            border: 1px solid transparent;
        }
        [data-testid="stSidebar"] div[role="radiogroup"] > label:hover {
            background-color: rgba(255, 255, 255, 0.18);
            border-color: rgba(255, 255, 255, 0.3);
        }
        
        [data-testid="stSidebar"] .stButton > button {
            background-color: #DC2626 !important;
            color: white !important;
            border: none;
            border-radius: 8px;
            font-weight: 600;
        }
        [data-testid="stSidebar"] .stButton > button:hover {
            background-color: #B91C1C !important;
        }
    </style>
""", unsafe_allow_html=True)

# --- 2. MENÚ LATERAL ---
with st.sidebar:
    # Encabezado institucional limpio
    st.markdown("## 📦 Economato")
    st.caption("Sistema de Gestión de Inventario")
    st.divider()

    opcion = st.radio(
        "MENÚ PRINCIPAL",
        [
            "📊 Stock Actual",
            "📤 Registrar Retiro",
            "📄 Cargar Orden de Compra (PDF)",            
            "📋 Historial de Movimientos",
            "👥 Personal Autorizado"
        ],
        label_visibility="collapsed"  # Oculta el título redundante del radio
    )

    st.divider()

    # Indicador rápido de estado en la parte inferior
    st.markdown("🟢 **Sesión:** Administrador")
    if st.button("🚪 Cerrar sesión", use_container_width=True):
        st.session_state.autenticado = False
        st.rerun()

# --- FUNCIÓN EXTRACTORA DE PDF (SIU-DIAGUITA) ---
def parsear_numero_ar(valor_str):
    limpio = str(valor_str).replace("$", "").replace(".", "").replace(",", ".").strip()
    return int(float(limpio))

def extraer_datos_oc(archivo_pdf):
    items = []
    numero_oc = "S/N"

    with pdfplumber.open(archivo_pdf) as pdf:
        for i, pagina in enumerate(pdf.pages):
            texto = pagina.extract_text() or ""
            if i == 0:
                match_oc = re.search(r"Nro orden de compra:\s*([^\s\n]+)", texto)
                if match_oc:
                    numero_oc = match_oc.group(1).strip()

            tablas = pagina.extract_tables()
            for tabla in tablas:
                for fila in tabla:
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

# ==========================================
# VISTA 1: REGISTRAR RETIRO DE ARTÍCULOS (MÚLTIPLE)
# ==========================================
if opcion == "📤 Registrar Retiro":
    st.title("📤 Retiro de Artículos")

    # Inicializamos el carrito de retiro en la memoria de sesión
    if "carrito_retiro" not in st.session_state:
        st.session_state.carrito_retiro = []

    if st.session_state.get("retiro_exitoso"):
        st.success(st.session_state.retiro_exitoso)
        del st.session_state["retiro_exitoso"]

    df_art = conn.query("SELECT id, descripcion, unidad, stock_actual FROM articulos WHERE stock_actual > 0 ORDER BY descripcion;", ttl=0)
    df_pers = conn.query("SELECT id, legajo_dni, nombre_completo, area_sector FROM personal_autorizado WHERE activo = TRUE ORDER BY nombre_completo;", ttl=0)

    if df_art.empty:
        st.warning("⚠️ No hay artículos con stock disponible para retirar. Cargá primero una Orden de Compra.")
    elif df_pers.empty:
        st.warning("⚠️ No hay personal autorizado activo. Agregá personal en la sección 'Personal Autorizado'.")
    else:
        # 1. Datos generales del retiro (Responsable y Observaciones)
        opciones_pers = {
            f"{row['nombre_completo']}"
            + (f" - {row['area_sector']}" if row['area_sector'] else "")
            + (f" (Leg/DNI: {row['legajo_dni']})" if row['legajo_dni'] else ""): row['id']
            for _, row in df_pers.iterrows()
        }

        col_p1, col_p2 = st.columns([1, 1])
        with col_p1:
            pers_seleccionado_label = st.selectbox("👤 Personal que retira:", list(opciones_pers.keys()))
        with col_p2:
            observaciones = st.text_input("📝 Observaciones / Destino (opcional):", placeholder="Ej: Pedido interno N° 45 / Limpieza 2do piso")

        st.divider()

        # 2. Selector para ir agregando artículos al carrito
        st.subheader("Agregar artículos al pedido")

        # Calculamos cuánto ya está reservado en el carrito para mostrar el disponible real
        reservado_por_art = {}
        for item in st.session_state.carrito_retiro:
            reservado_por_art[item["id"]] = reservado_por_art.get(item["id"], 0) + item["cantidad"]

        opciones_art = {}
        for _, row in df_art.iterrows():
            disp_real = int(row["stock_actual"]) - reservado_por_art.get(int(row["id"]), 0)
            if disp_real > 0:
                label = f"{row['descripcion']} (Disponible: {disp_real} {row['unidad']})"
                opciones_art[label] = {
                    "id": int(row["id"]),
                    "descripcion": row["descripcion"],
                    "unidad": row["unidad"],
                    "disp_real": disp_real
                }

        if not opciones_art:
            st.info("ℹ️ Ya agregaste todo el stock disponible al carrito.")
        else:
            col_a1, col_a2, col_a3 = st.columns([3, 1, 1])
            with col_a1:
                art_seleccionado_label = st.selectbox("Seleccionar Artículo:", list(opciones_art.keys()))
            with col_a2:
                art_actual = opciones_art[art_seleccionado_label]
                cantidad_retiro = st.number_input(
                    "Cantidad:",
                    min_value=1,
                    max_value=art_actual["disp_real"],
                    step=1,
                    value=1
                )
            with col_a3:
                st.write("")  # Espaciador para alinear el botón con los inputs
                st.write("")
                if st.button("➕ Agregar", use_container_width=True):
                    # Si el artículo ya estaba en el carrito, sumamos la cantidad
                    encontrado = False
                    for item in st.session_state.carrito_retiro:
                        if item["id"] == art_actual["id"]:
                            item["cantidad"] += cantidad_retiro
                            encontrado = True
                            break
                    if not encontrado:
                        st.session_state.carrito_retiro.append({
                            "id": art_actual["id"],
                            "Artículo": art_actual["descripcion"],
                            "cantidad": cantidad_retiro,
                            "Unidad": art_actual["unidad"]
                        })
                    st.rerun()

        # 3. Vista previa del carrito y confirmación final
        if st.session_state.carrito_retiro:
            st.divider()
            st.subheader("🛒 Detalle de artículos a entregar")

            df_carrito = pd.DataFrame(st.session_state.carrito_retiro)[["Artículo", "cantidad", "Unidad"]]
            df_carrito = df_carrito.rename(columns={"cantidad": "Cantidad"})
            st.dataframe(df_carrito, use_container_width=True, hide_index=True)

            col_b1, col_b2 = st.columns([1, 3])
            with col_b1:
                if st.button("🗑️ Vaciar lista", use_container_width=True):
                    st.session_state.carrito_retiro = []
                    st.rerun()
            with col_b2:
                if st.button("✅ Confirmar Entrega Completa", type="primary", use_container_width=True):
                    pers_id = int(opciones_pers[pers_seleccionado_label])
                    obs_val = observaciones.strip() if observaciones else None

                    try:
                        with conn.session as s:
                            for item in st.session_state.carrito_retiro:
                                # 1. Descontamos stock de cada artículo
                                s.execute(
                                    text("UPDATE articulos SET stock_actual = stock_actual - :cant, actualizado_en = CURRENT_TIMESTAMP WHERE id = :id"),
                                    {"cant": item["cantidad"], "id": item["id"]}
                                )
                                # 2. Insertamos cada renglón en la tabla retiros
                                s.execute(
                                    text("""
                                        INSERT INTO retiros (articulo_id, personal_id, cantidad, observaciones)
                                        VALUES (:art_id, :pers_id, :cant, :obs)
                                    """),
                                    {
                                        "art_id": item["id"],
                                        "pers_id": pers_id,
                                        "cant": item["cantidad"],
                                        "obs": obs_val
                                    }
                                )
                            s.commit()

                        nombre_retira = pers_seleccionado_label.split(" - ")[0].split(" (Leg/DNI:")[0]
                        total_items = len(st.session_state.carrito_retiro)
                        st.session_state.carrito_retiro = []
                        st.session_state.retiro_exitoso = f"✅ Entrega registrada: {total_items} artículo(s) entregados a {nombre_retira}."
                        st.rerun()
                    except Exception as e:
                        st.error("❌ Error al registrar la entrega:")
                        st.code(str(e))

# ==========================================
# VISTA 2: CARGAR ORDEN DE COMPRA (PDF)
# ==========================================
elif opcion == "📄 Cargar Orden de Compra (PDF)":
    st.title("📄 Carga Automática desde Orden de Compra")
    st.write("Subí el archivo PDF generado por SIU-Diaguita para extraer los artículos e impactar el stock.")

    if "uploader_key" not in st.session_state:
        st.session_state.uploader_key = 0

    if st.session_state.get("carga_exitosa"):
        st.success(st.session_state.carga_exitosa)
        del st.session_state["carga_exitosa"]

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

                    st.session_state.carga_exitosa = f"🎉 ¡Stock actualizado! Se ingresaron {len(df_editado)} ítems de la OC {nro_oc_confirmado}."
                    st.session_state.uploader_key += 1
                    st.rerun()
                except Exception as e:
                    st.error("❌ Error al guardar en la base de datos:")
                    st.code(str(e))
# ==========================================
# VISTA 3: STOCK ACTUAL
# ==========================================
elif opcion == "📊 Stock Actual":
    st.title("📊 Inventario Disponible")
    buscar = st.text_input("🔍 Buscar artículo:", placeholder="Escribí para filtrar...")
    df_stock = conn.query(
        'SELECT id, descripcion AS "Artículo", unidad AS "Unidad", stock_actual AS "Stock Actual", actualizado_en AS "Última Actualización" FROM articulos ORDER BY descripcion;',
        ttl=0
    )

    if buscar:
        df_stock = df_stock[df_stock["Artículo"].str.contains(buscar, case=False, na=False)]

    st.dataframe(df_stock, use_container_width=True, hide_index=True)

# ==========================================
# VISTA 4: GESTIÓN DE PERSONAL AUTORIZADO
# ==========================================
elif opcion == "👥 Personal Autorizado":
    st.title("👥 Gestión de Personal Autorizado")

    with st.expander("➕ Agregar nueva persona autorizada", expanded=True):
        with st.form("form_nuevo_personal", clear_on_submit=True):
            col1, col2, col3 = st.columns(3)
            with col1:
                legajo = st.text_input("Legajo o DNI (opcional):")
            with col2:
                nombre = st.text_input("Nombre y Apellido:")
            with col3:
                sector = st.text_input("Área / Sector (opcional):", placeholder="Ej: Laboratorio, Mantenimiento")

            if st.form_submit_button("Guardar Persona", type="primary"):
                if not nombre.strip():
                    st.error("❌ El Nombre y Apellido es obligatorio.")
                else:
                    try:
                        legajo_val = legajo.strip() if legajo.strip() else None
                        sector_val = sector.strip() if sector.strip() else None

                        with conn.session as s:
                            s.execute(
                                text("INSERT INTO personal_autorizado (legajo_dni, nombre_completo, area_sector) VALUES (:leg, :nom, :sec)"),
                                {"leg": legajo_val, "nom": nombre.strip(), "sec": sector_val}
                            )
                            s.commit()
                        st.success(f"✅ {nombre} fue agregado al personal autorizado.")
                        st.rerun()
                    except Exception as e:
                        st.error("❌ No se pudo guardar (si cargaste un Legajo/DNI, verificá que no esté repetido).")

    st.subheader("Nómina actual")
    df_nomina = conn.query(
        'SELECT id, COALESCE(legajo_dni, \'-\') AS "Legajo/DNI", nombre_completo AS "Nombre", COALESCE(area_sector, \'-\') AS "Sector", activo AS "Activo" FROM personal_autorizado ORDER BY nombre_completo;',
        ttl=0
    )
    st.dataframe(df_nomina, use_container_width=True, hide_index=True)

    if not df_nomina.empty:
        st.divider()
        st.subheader("Habilitar / Deshabilitar permiso de retiro")
        col_a, col_b = st.columns([3, 1])
        with col_a:
            pers_estado = st.selectbox(
                "Seleccionar persona:",
                df_nomina["Nombre"].tolist(),
                key="sel_estado_pers"
            )
        with col_b:
            fila_sel = df_nomina[df_nomina["Nombre"] == pers_estado].iloc[0]
            nuevo_estado = not bool(fila_sel["Activo"])
            texto_boton = "🚫 Desactivar" if fila_sel["Activo"] else "✅ Reactivar"
            if st.button(texto_boton, use_container_width=True):
                with conn.session as s:
                    s.execute(
                        text("UPDATE personal_autorizado SET activo = :est WHERE id = :id"),
                        {"est": nuevo_estado, "id": int(fila_sel["id"])}
                    )
                    s.commit()
                st.rerun()

# ==========================================
# VISTA 5: HISTORIAL DE MOVIMIENTOS
# ==========================================
elif opcion == "📋 Historial de Movimientos":
    st.title("📋 Historial de Entradas y Salidas")
    tab1, tab2 = st.tabs(["📤 Historial de Retiros", "📥 Historial de Órdenes de Compra"])

    with tab1:
        df_ret = conn.query("""
            SELECT 
                r.fecha_retiro AS "Fecha y Hora",
                a.descripcion AS "Artículo",
                r.cantidad AS "Cantidad",
                a.unidad AS "Unidad",
                p.nombre_completo AS "Retirado por",
                COALESCE(p.area_sector, '-') AS "Sector",
                COALESCE(r.observaciones, '-') AS "Observaciones"
            FROM retiros r
            JOIN articulos a ON r.articulo_id = a.id
            JOIN personal_autorizado p ON r.personal_id = p.id
            ORDER BY r.fecha_retiro DESC;
        """, ttl=0)
        st.dataframe(df_ret, use_container_width=True, hide_index=True)

    with tab2:
        df_ing = conn.query("""
            SELECT 
                i.fecha_carga AS "Fecha de Carga",
                i.numero_oc AS "Orden de Compra",
                a.descripcion AS "Artículo",
                i.cantidad AS "Cantidad Ingresada",
                a.unidad AS "Unidad"
            FROM ingresos_oc i
            JOIN articulos a ON i.articulo_id = a.id
            ORDER BY i.fecha_carga DESC;
        """, ttl=0)
        st.dataframe(df_ing, use_container_width=True, hide_index=True)



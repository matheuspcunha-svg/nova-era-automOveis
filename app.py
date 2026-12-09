import os
import hmac
from functools import wraps
from decimal import Decimal, InvalidOperation

from werkzeug.security import generate_password_hash, check_password_hash

import mysql.connector
from mysql.connector import Error, IntegrityError

from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    jsonify,
    flash,
    session,
)


# ==========================================================
# CONFIGURAÇÃO DO FLASK
# ==========================================================

app = Flask(__name__)
app.secret_key = os.getenv(
    "FLASK_SECRET_KEY",
    "nova-era-motors-local-dev"
)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
)

# Dados temporários da atividade da escola.
# Eles ficam na memória enquanto o servidor estiver ligado.
alunos = []
proximo_aluno_id = 1


# ==========================================================
# PROTEÇÃO DA ÁREA ADMINISTRATIVA
# ==========================================================

def admin_required(func):
    @wraps(func)
    def verificar_acesso(*args, **kwargs):
        if not session.get("admin_logado"):
            flash("Faça login para acessar a área administrativa.", "erro")
            return redirect(url_for("admin_login"))
        return func(*args, **kwargs)

    return verificar_acesso


# ==========================================================
# CONEXÃO COM MYSQL
# ==========================================================

def conectar_mysql():
    return mysql.connector.connect(
        host=os.getenv("MYSQL_HOST", "127.0.0.1"),
        user=os.getenv("MYSQL_USER", "root"),
        password=os.getenv("MYSQL_PASSWORD", "senai105"),
        database=os.getenv("MYSQL_DATABASE", "nova_era_motors"),
        autocommit=False,
    )


def consultar(sql, parametros=(), uma_linha=False):
    conexao = conectar_mysql()
    cursor = conexao.cursor(dictionary=True)

    try:
        cursor.execute(sql, parametros)
        if uma_linha:
            return cursor.fetchone()
        return cursor.fetchall()
    finally:
        cursor.close()
        conexao.close()


def executar(sql, parametros=()):
    conexao = conectar_mysql()
    cursor = conexao.cursor()

    try:
        cursor.execute(sql, parametros)
        conexao.commit()
        return cursor.lastrowid
    except Exception:
        conexao.rollback()
        raise
    finally:
        cursor.close()
        conexao.close()


def erro_banco(mensagem_padrao="Não foi possível concluir a operação."):
    flash(mensagem_padrao, "erro")


# ==========================================================
# LOGIN E LOGOUT DO ADMINISTRADOR
# ==========================================================

@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if session.get("admin_logado"):
        return redirect(url_for("admin"))

    if request.method == "POST":
        usuario = request.form.get("usuario", "").strip()
        senha = request.form.get("senha", "")

        usuario_correto = os.getenv(
            "ADMIN_USER",
            os.getenv("GestaoInteligente214", "GestaoInteligente214"),
        )
        senha_correta = os.getenv(
            "ADMIN_PASSWORD",
            os.getenv("Senai214", "Senai214"),
        )

        if not usuario_correto or not senha_correta:
            flash(
                "O acesso administrativo não foi configurado no servidor.",
                "erro",
            )
            return render_template("admin_login.html"), 503

        usuario_valido = hmac.compare_digest(usuario, usuario_correto)
        senha_valida = hmac.compare_digest(senha, senha_correta)

        if usuario_valido and senha_valida:
            session["admin_logado"] = True
            flash(
                "Acesso autorizado. Bem-vindo à área administrativa!",
                "sucesso",
            )
            return redirect(url_for("admin"))

        flash("Usuário ou senha incorretos.", "erro")

    return render_template("admin_login.html")


@app.route("/admin/logout", methods=["POST"])
@admin_required
def admin_logout():
    # Remove somente o acesso administrativo. O carrinho é mantido.
    session.pop("admin_logado", None)
    flash("Você saiu da área administrativa.", "sucesso")
    return redirect(url_for("admin_login"))


# ==========================================================
# LOGIN E CADASTRO DOS CLIENTES
# ==========================================================

def garantir_coluna_senha_cliente():
    coluna = consultar(
        "SHOW COLUMNS FROM clientes LIKE 'senha_hash'",
        uma_linha=True,
    )
    if not coluna:
        executar("ALTER TABLE clientes ADD COLUMN senha_hash VARCHAR(255) NULL")


@app.route("/login", methods=["GET", "POST"])
def login_cliente():
    if session.get("cliente_logado"):
        return redirect(url_for("inicio"))

    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        senha = request.form.get("senha", "")

        try:
            garantir_coluna_senha_cliente()
            cliente = consultar(
                """
                SELECT id_cliente, nome, email, senha_hash
                FROM clientes
                WHERE LOWER(TRIM(email)) = %s
                LIMIT 1
                """,
                (email,),
                uma_linha=True,
            )

            if not cliente or not cliente.get("senha_hash"):
                flash("E-mail ou senha incorretos.", "erro")
            elif not check_password_hash(cliente["senha_hash"], senha):
                flash("E-mail ou senha incorretos.", "erro")
            else:
                session["cliente_logado"] = True
                session["cliente_id"] = cliente["id_cliente"]
                session["cliente_nome"] = cliente["nome"]
                flash("Login realizado com sucesso!", "sucesso")
                return redirect(request.args.get("next") or url_for("inicio"))
        except Error:
            flash("Não foi possível realizar o login.", "erro")

    return render_template("login.html")


@app.route("/criar-conta", methods=["GET", "POST"])
def criar_conta():
    if session.get("cliente_logado"):
        return redirect(url_for("inicio"))

    dados = None
    if request.method == "POST":
        dados = {
            campo: request.form.get(campo, "").strip()
            for campo in ("nome", "cpf", "telefone", "email", "endereco", "senha")
        }
        confirmar_senha = request.form.get("confirmar_senha", "")

        if not dados["nome"] or not dados["cpf"] or not dados["email"] or len(dados["senha"]) < 6:
            flash("Preencha os dados e use uma senha com pelo menos 6 caracteres.", "erro")
            return render_template("criar_conta.html", dados=dados), 400

        if dados["senha"] != confirmar_senha:
            flash("As senhas não conferem.", "erro")
            return render_template("criar_conta.html", dados=dados), 400

        try:
            garantir_coluna_senha_cliente()
            existente = consultar(
                "SELECT id_cliente FROM clientes WHERE cpf = %s OR LOWER(TRIM(email)) = LOWER(%s)",
                (dados["cpf"], dados["email"]),
                uma_linha=True,
            )

            senha_hash = generate_password_hash(dados["senha"])
            if existente:
                executar(
                    """
                    UPDATE clientes
                    SET nome = %s, cpf = %s, telefone = %s, email = %s,
                        endereco = %s, senha_hash = %s
                    WHERE id_cliente = %s
                    """,
                    (
                        dados["nome"], dados["cpf"], dados["telefone"] or None,
                        dados["email"], dados["endereco"] or None,
                        senha_hash, existente["id_cliente"],
                    ),
                )
                id_cliente = existente["id_cliente"]
            else:
                id_cliente = executar(
                    """
                    INSERT INTO clientes
                        (nome, cpf, telefone, email, endereco, senha_hash)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        dados["nome"], dados["cpf"], dados["telefone"] or None,
                        dados["email"], dados["endereco"] or None,
                        senha_hash,
                    ),
                )

            session["cliente_logado"] = True
            session["cliente_id"] = id_cliente
            session["cliente_nome"] = dados["nome"]
            flash("Conta criada com sucesso!", "sucesso")
            return redirect(url_for("inicio"))
        except IntegrityError:
            flash("CPF ou e-mail já cadastrado.", "erro")
        except Error:
            flash("Não foi possível criar a conta.", "erro")

        return render_template("criar_conta.html", dados=dados), 400

    return render_template("criar_conta.html", dados=dados)


@app.route("/logout", methods=["POST"])
def logout_cliente():
    session.pop("cliente_logado", None)
    session.pop("cliente_id", None)
    session.pop("cliente_nome", None)
    flash("Você saiu da sua conta.", "sucesso")
    return redirect(url_for("inicio"))


# ==========================================================
# PAINEL ADMINISTRATIVO
# ==========================================================

@app.route("/admin")
@admin_required
def admin():
    try:
        resumo = consultar(
            """
            SELECT
                (SELECT COUNT(*) FROM clientes) AS total_clientes,
                (SELECT COUNT(*) FROM veiculos) AS total_veiculos,
                (SELECT COUNT(*) FROM funcionarios) AS total_funcionarios,
                (SELECT COUNT(*) FROM vendas) AS total_vendas,
                (SELECT COUNT(*) FROM contatos) AS total_contatos
            """,
            uma_linha=True,
        )
    except Error:
        resumo = {
            "total_clientes": "-",
            "total_veiculos": "-",
            "total_funcionarios": "-",
            "total_vendas": "-",
            "total_contatos": "-",
        }
        flash(
            "Não foi possível carregar os indicadores do banco de dados.",
            "erro",
        )

    return render_template("admin.html", resumo=resumo)


# ==========================================================
# PÁGINA INICIAL - SITE PÚBLICO
# ==========================================================
    
@app.route("/")
def inicio():
    # Recebe os filtros enviados pela página
    marca = request.args.get("marca", "").strip()
    ano = request.args.get("ano", "").strip()
    cor = request.args.get("cor", "").strip()
    preco_min = request.args.get("preco_min", "").strip()
    preco_max = request.args.get("preco_max", "").strip()

    # Consulta os veículos disponíveis
    sql = """
        SELECT
            id_veiculo,
            marca,
            modelo,
            ano,
            cor,
            quilometragem,
            preco
        FROM veiculos
        WHERE status = 'Disponivel'
    """

    parametros = []

    # Aplica os filtros selecionados
    if marca:
        sql += " AND marca = %s"
        parametros.append(marca)

    if ano:
        sql += " AND ano = %s"
        parametros.append(ano)

    if cor:
        sql += " AND cor = %s"
        parametros.append(cor)

    if preco_min:
        try:
            sql += " AND preco >= %s"
            parametros.append(Decimal(preco_min.replace(",", ".")))
        except InvalidOperation:
            flash("Preço mínimo inválido.", "erro")
            preco_min = ""

    if preco_max:
        try:
            sql += " AND preco <= %s"
            parametros.append(Decimal(preco_max.replace(",", ".")))
        except InvalidOperation:
            flash("Preço máximo inválido.", "erro")
            preco_max = ""

    sql += " ORDER BY marca, modelo"

    # Busca os veículos com os filtros aplicados
    veiculos_catalogo = consultar(sql, tuple(parametros))

    # Mantém os IDs usados pelos cards atuais
    todos_veiculos = consultar(
        """
        SELECT id_veiculo, marca, modelo
        FROM veiculos
        WHERE status = 'Disponivel'
        """
    )

    ids_veiculos = {
        f"{v['marca']} {v['modelo']}": v["id_veiculo"]
        for v in todos_veiculos
    }

    # Opções disponíveis para os filtros
    marcas_disponiveis = consultar(
        """
        SELECT DISTINCT marca
        FROM veiculos
        WHERE status = 'Disponivel'
        ORDER BY marca
        """
    )

    anos_disponiveis = consultar(
        """
        SELECT DISTINCT ano
        FROM veiculos
        WHERE status = 'Disponivel'
        ORDER BY ano DESC
        """
    )

    cores_disponiveis = consultar(
        """
        SELECT DISTINCT cor
        FROM veiculos
        WHERE status = 'Disponivel'
          AND cor IS NOT NULL
          AND cor <> ''
        ORDER BY cor
        """
    )

    return render_template(
        "index.html",
        ids_veiculos=ids_veiculos,
        veiculos_catalogo=veiculos_catalogo,
        marcas_disponiveis=marcas_disponiveis,
        anos_disponiveis=anos_disponiveis,
        cores_disponiveis=cores_disponiveis,
        filtros={
            "marca": marca,
            "ano": ano,
            "cor": cor,
            "preco_min": preco_min,
            "preco_max": preco_max
        }
    )

# ==========================================================
# PÁGINAS DAS MARCAS - SITE PÚBLICO
# ==========================================================



@app.route("/marca/<marca>")
def pagina_marca(marca):

    marcas = {
        "fiat": "Fiat",
        "volkswagen": "Volkswagen",
        "chevrolet": "Chevrolet",
        "byd": "BYD",
        "hyundai": "Hyundai",
        "toyota": "Toyota",
        "mitsubishi": "Mitsubishi",
        "audi": "Audi",
    }

    marca = marca.lower()

    if marca not in marcas:
        return render_template(
            "mensagem.html",
            titulo="Marca não encontrada",
            mensagem="A marca selecionada não existe em nosso catálogo.",
            tipo="erro",
        ), 404

    nome_marca = marcas[marca]

    # Imagens dos veículos
    imagens = {
        # BYD
        "BYD Dolphin Mini": "Imagens/BydDolphin Mini.png",
        "BYD Dolphin": "Imagens/BydDolphin.png",
        "BYD Atto 2": "Imagens/BydAtto2.png",
        "BYD King": "Imagens/BydKing.png",
        "BYD Song Pro": "Imagens/BydSongPro.png",

        # Fiat
        "Fiat Mobi": "Imagens/FiatMobi.png",
        "Fiat Argo": "Imagens/FiatArgo.png",
        "Fiat Cronos": "Imagens/FiatCronos.png",
        "Fiat Fastback": "Imagens/FiatFastBack.png",
        "Fiat Toro": "Imagens/FiatToro.png",

        # Volkswagen
        "Volkswagen Polo Track": "Imagens/VolkswagenPoloTrack.png",
        "Volkswagen Golf GTI": "Imagens/VolkswagenGolfGTI.png",
        "Volkswagen Nivus": "Imagens/VolkswagenNivus.png",
        "Volkswagen Tera": "Imagens/VolkswagenTera.png",
        "Volkswagen T-Cross": "Imagens/VolkswagenT-Cross.png",
        "Volkswagen Nivus GTS": "Imagens/nivusgts.webp",

       # Chevrolet
        "Chevrolet Onix": "Imagens/ChevroletOnix.png",
        "Chevrolet Tracker|Vermelho": "Imagens/ChevroletTrackerVER.jpg",
        "Chevrolet Tracker|Prata": "Imagens/ChevroletTracker.png",
        "Chevrolet Sonic": "Imagens/ChevroletSonic.png",
        "Chevrolet Montana": "Imagens/ChevroletMontana.png",
        "Chevrolet S10": "Imagens/ChevroletS10.png",    
        # Hyundai
        "Hyundai HB20": "Imagens/HyundaiHB20.png",
        "Hyundai i20": "Imagens/HyundaiI20.png",
        "Hyundai Creta": "Imagens/HyundaiCreta.png",
        "Hyundai Palisade": "Imagens/HyundaiPalisade.png",
        "Hyundai IONIQ 5": "Imagens/HyundaiIONIQ5.png",

        # Toyota
        "Toyota Yaris Cross": "Imagens/ToyotaYarisCross.png",
        "Toyota SW4": "Imagens/ToyotaSW4.png",
        "Toyota RAV4": "Imagens/ToyotaRAV4.png",
        "Toyota Corolla|Cinza": "Imagens/ToyotaCorollaCinza.png",
        "Toyota Corolla|Preto": "Imagens/ToyotaCorollaPreto.png",
        "Toyota Corolla": "Imagens/ToyotaCorollaPreto.png",
        "Toyota bZ4X": "Imagens/ToyotabZ4X.png",

        # Mitsubishi
        "Mitsubishi Eclipse Cross": "Imagens/MitsubishiEclipseCross.png",
        "Mitsubishi Triton": "Imagens/MitsubishiTriton.png",
        "Mitsubishi Outlander": "Imagens/MitsubishiOutlander.png",
        "Mitsubishi Pajero Sport": "Imagens/MitsubishiPajero.png",
        "Mitsubishi Lancer": "Imagens/MitsubishiLancer.png",

        # Audi
        "Audi A3 Sportback": "Imagens/AudiA3.png",
        "Audi Q3": "Imagens/AudiQ3.png",
        "Audi Q5": "Imagens/AudiQ5.png",
        "Audi A6 Sedan": "Imagens/AudiA6Sedan.png",
        "Audi A4 Sedan": "Imagens/Audi.webp",

        # Outros veículos
        "Volvo EX30": "Imagens/volvo.webp",
        "BMW 320i M Sport": "Imagens/bmw.webp",
        "Jeep Compass Limited": "Imagens/jeep.webp",
        "Porsche Macan": "Imagens/porsche.webp",
        "Audi A4 Sedan": "Imagens/audi.webp",
    }

    try:
        veiculos = consultar(
            """
            SELECT
                MIN(id_veiculo) AS id_veiculo,
                marca,
                modelo,
                ano,
                cor,
                quilometragem,
                status,
                preco
            FROM veiculos
            WHERE LOWER(marca) = LOWER(%s)
              AND status = 'Disponivel'
            GROUP BY
                marca,
                modelo,
                ano,
                cor,
                quilometragem,
                status,
                preco
            ORDER BY modelo, cor
            """,
            (nome_marca,),
        )

        veiculos_adicionais_audi = [
            {
                "id_veiculo": None,
                "marca": "Audi",
                "modelo": "A3 Sportback",
                "ano": 2024,
                "cor": "Branco",
                "quilometragem": 8500,
                "status": "Disponivel",
                "preco": Decimal("189900.00"),
                "imagem": "Imagens/audi.webp",
            },
            {
                "id_veiculo": None,
                "marca": "Audi",
                "modelo": "Q3",
                "ano": 2024,
                "cor": "Preto",
                "quilometragem": 0,
                "status": "Disponivel",
                "preco": Decimal("269900.00"),
                "imagem": "Imagens/audi.webp",
            },
            {
                "id_veiculo": None,
                "marca": "Audi",
                "modelo": "Q5",
                "ano": 2025,
                "cor": "Cinza",
                "quilometragem": 0,
                "status": "Disponivel",
                "preco": Decimal("389900.00"),
                "imagem": "Imagens/audi.webp",
            },
            {
                "id_veiculo": None,
                "marca": "Audi",
                "modelo": "A6 Sedan",
                "ano": 2023,
                "cor": "Azul",
                "quilometragem": 28000,
                "status": "Disponivel",
                "preco": Decimal("349900.00"),
                "imagem": "Imagens/audi.webp",
            },
        ]

        if nome_marca == "Audi":
            modelos_existentes = {
                veiculo["modelo"].lower()
                for veiculo in veiculos
            }

            veiculos.extend(
                veiculo
                for veiculo in veiculos_adicionais_audi
                if veiculo["modelo"].lower() not in modelos_existentes
            )

        for veiculo in veiculos:
            nome_completo = f"{veiculo['marca']} {veiculo['modelo']}"
            nome_com_cor = f"{nome_completo}|{veiculo.get('cor', '').strip()}"

            veiculo["imagem"] = imagens.get(
                nome_com_cor,
                imagens.get(nome_completo, "Imagens/NVE.png")
            )

        return render_template(
            "pagina_marca.html",
            marca=nome_marca,
            veiculos=veiculos,
        )

    except Error:
        return render_template(
            "mensagem.html",
            titulo="Erro ao carregar a marca",
            mensagem="Não foi possível consultar os veículos desta marca.",
            tipo="erro",
        ), 500

# ==========================================================
# CLIENTES - ÁREA ADMINISTRATIVA
# ==========================================================

@app.route("/clientes")
@admin_required
def consultar_clientes():
    try:
        clientes = consultar(
            """
            SELECT id_cliente, nome, cpf, telefone, email, endereco
            FROM clientes
            ORDER BY id_cliente DESC
            """
        )
        return render_template("consulta.html", clientes=clientes)
    except Error:
        return render_template(
            "consulta.html",
            clientes=[],
            erro="Não foi possível consultar os clientes.",
        ), 500


@app.route("/clientes/cadastrar", methods=["GET", "POST"])
@admin_required
def cadastrar_cliente():
    if request.method == "GET":
        return render_template("cadastro_cliente.html")

    dados = {
        campo: request.form.get(campo, "").strip()
        for campo in ("nome", "cpf", "telefone", "email", "endereco")
    }

    if not dados["nome"] or not dados["cpf"] or not dados["email"]:
        flash("Preencha nome, CPF e e-mail.", "erro")
        return render_template("cadastro_cliente.html", dados=dados), 400

    try:
        executar(
            """
            INSERT INTO clientes (nome, cpf, telefone, email, endereco)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (
                dados["nome"],
                dados["cpf"],
                dados["telefone"] or None,
                dados["email"],
                dados["endereco"] or None,
            ),
        )
        flash("Cliente cadastrado com sucesso!", "sucesso")
        return redirect(url_for("consultar_clientes"))
    except IntegrityError:
        flash("Esse CPF já está cadastrado. Confira o número informado.", "erro")
    except Error:
        flash("Erro ao salvar o cliente. Verifique o banco de dados.", "erro")

    return render_template("cadastro_cliente.html", dados=dados), 400


# ==========================================================
# VEÍCULOS - ÁREA ADMINISTRATIVA
# ==========================================================

@app.route("/veiculos")
@admin_required
def consultar_veiculos():
    try:
        veiculos = consultar(
            """
            SELECT
                id_veiculo, marca, modelo, ano, cor, placa,
                quilometragem, status, preco
            FROM veiculos
            ORDER BY id_veiculo DESC
            """
        )
        return render_template("veiculos.html", veiculos=veiculos)
    except Error:
        return render_template(
            "veiculos.html",
            veiculos=[],
            erro="Não foi possível consultar os veículos.",
        ), 500


@app.route("/veiculos/cadastrar", methods=["GET", "POST"])
@admin_required
def cadastrar_veiculo():
    if request.method == "GET":
        return render_template("cadastro_veiculo.html")

    dados = {
        campo: request.form.get(campo, "").strip()
        for campo in (
            "marca", "modelo", "ano", "cor", "placa",
            "quilometragem", "status", "preco",
        )
    }

    try:
        ano = int(dados["ano"])
        km = int(dados["quilometragem"] or 0)
        preco = Decimal(dados["preco"].replace(",", "."))

        marca_normalizada = dados["marca"].strip().lower()
        if marca_normalizada in ("mitsubishi", "fiat", "volkswagen"):
            km = 0

        if (
            not dados["marca"]
            or not dados["modelo"]
            or not dados["placa"]
            or ano < 1900
            or km < 0
            or preco <= 0
        ):
            raise ValueError

        status = dados["status"] or "Disponivel"
        if status not in ("Disponivel", "Vendido", "Reservado"):
            raise ValueError

        executar(
            """
            INSERT INTO veiculos
                (marca, modelo, ano, cor, placa, quilometragem, status, preco)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                dados["marca"],
                dados["modelo"],
                ano,
                dados["cor"] or None,
                dados["placa"].upper(),
                km,
                status,
                preco,
            ),
        )

        flash("Veículo cadastrado com sucesso!", "sucesso")
        return redirect(url_for("consultar_veiculos"))

    except (ValueError, InvalidOperation):
        flash(
            "Confira ano, quilometragem, preço e os campos obrigatórios.",
            "erro",
        )
    except IntegrityError:
        flash("Essa placa já está cadastrada.", "erro")
    except Error:
        flash(
            "Erro ao salvar o veículo. Verifique a conexão com o MySQL.",
            "erro",
        )

    return render_template("cadastro_veiculo.html", dados=dados), 400


# ==========================================================
# DETALHES DO VEÍCULO - PÁGINA PÚBLICA
# ==========================================================

@app.route("/veiculo")
def detalhe_veiculo():
    modelo = request.args.get("modelo", "").strip()

    if not modelo:
        flash("Nenhum veículo foi selecionado.", "erro")
        return redirect(url_for("inicio"))

    imagens = {
        "Volvo EX30": "Imagens/volvo.webp",
        "Toyota Yaris Cross": "Imagens/ToyotaYarisCross.png",
        "Toyota SW4": "Imagens/ToyotaSW4.png",
        "Toyota RAV4": "Imagens/ToyotaRAV4.png",
        "Toyota Corolla": "Imagens/ToyotaCorollaPreto.png",
        "Toyota bZ4X": "Imagens/ToyotabZ4X.png",
        "Volkswagen Nivus GTS": "Imagens/nivusgts.webp",
        "Chevrolet Tracker": "Imagens/chevrolet.webp",
        "BMW 320i M Sport": "Imagens/bmw.webp",
        "Jeep Compass Limited": "Imagens/jeep.webp",
        "Porsche Macan": "Imagens/porsche.webp",
        "Audi A4 Sedan": "Imagens/audi.webp",
    }

    try:
        veiculo = consultar(
            """
            SELECT
                id_veiculo, marca, modelo, ano, cor, placa,
                quilometragem, status, preco
            FROM veiculos
            WHERE CONCAT(marca, ' ', modelo) = %s
              AND status = 'Disponivel'
            LIMIT 1
            """,
            (modelo,),
            uma_linha=True,
        )

        if not veiculo:
            return render_template(
                "mensagem.html",
                titulo="Veículo indisponível",
                mensagem=(
                    "Esse veículo não está cadastrado no estoque "
                    "ou não está disponível no momento."
                ),
                tipo="erro",
            ), 404

        imagem = imagens.get(modelo, "Imagens/volvo.webp")
        return render_template(
            "detalhe_veiculo.html",
            veiculo=veiculo,
            imagem=imagem,
        )

    except Error:
        return render_template(
            "mensagem.html",
            titulo="Erro ao consultar veículo",
            mensagem="Não foi possível carregar os dados do veículo.",
            tipo="erro",
        ), 500


# ==========================================================
# CARRINHO - ÁREA PÚBLICA
# ==========================================================

@app.route("/carrinho")
def visualizar_carrinho():
    carrinho = session.get("carrinho", [])

    if not carrinho:
        return render_template(
            "carrinho.html",
            veiculos=[],
            total=Decimal("0.00"),
        )

    try:
        placeholders = ", ".join(["%s"] * len(carrinho))
        veiculos = consultar(
            f"""
            SELECT id_veiculo, marca, modelo, ano, cor, preco
            FROM veiculos
            WHERE id_veiculo IN ({placeholders})
              AND status = 'Disponivel'
            """,
            tuple(carrinho),
        )

        total = sum(
            (Decimal(str(item["preco"])) for item in veiculos),
            Decimal("0.00"),
        )

        return render_template(
            "carrinho.html",
            veiculos=veiculos,
            total=total,
        )
    except Error:
        flash("Não foi possível carregar o carrinho.", "erro")
        return redirect(url_for("inicio"))


@app.route("/carrinho/adicionar/<int:id_veiculo>", methods=["POST"])
def adicionar_carrinho(id_veiculo):
    try:
        veiculo = consultar(
            """
            SELECT id_veiculo, marca, modelo, status
            FROM veiculos
            WHERE id_veiculo = %s
            """,
            (id_veiculo,),
            uma_linha=True,
        )

        if not veiculo or veiculo["status"] != "Disponivel":
            flash("Esse veículo não está disponível.", "erro")
            return redirect(url_for("inicio"))

        carrinho = session.get("carrinho", [])

        if id_veiculo not in carrinho:
            carrinho.append(id_veiculo)
            session["carrinho"] = carrinho
            flash("Veículo adicionado ao carrinho!", "sucesso")
        else:
            flash("Esse veículo já está no carrinho.", "erro")

        return redirect(url_for("visualizar_carrinho"))

    except Error:
        flash("Erro ao adicionar veículo ao carrinho.", "erro")
        return redirect(url_for("inicio"))


@app.route("/carrinho/remover/<int:id_veiculo>", methods=["POST"])
def remover_carrinho(id_veiculo):
    carrinho = session.get("carrinho", [])

    if id_veiculo in carrinho:
        carrinho.remove(id_veiculo)
        session["carrinho"] = carrinho
        flash("Veículo removido do carrinho.", "sucesso")

    return redirect(url_for("visualizar_carrinho"))


@app.route("/carrinho/finalizar", methods=["GET", "POST"])
def finalizar_compra():
    carrinho = session.get("carrinho", [])

    if not carrinho:
        flash("Seu carrinho está vazio.", "erro")
        return redirect(url_for("visualizar_carrinho"))

    try:
        placeholders = ", ".join(["%s"] * len(carrinho))
        veiculos = consultar(
            f"""
            SELECT id_veiculo, marca, modelo, ano, cor, preco
            FROM veiculos
            WHERE id_veiculo IN ({placeholders})
              AND status = 'Disponivel'
            """,
            tuple(carrinho),
        )

        if not veiculos:
            flash("Os veículos do carrinho não estão mais disponíveis.", "erro")
            session.pop("carrinho", None)
            return redirect(url_for("inicio"))

        total = sum(
            (Decimal(str(item["preco"])) for item in veiculos),
            Decimal("0.00"),
        )

        if request.method == "POST":
            dados = {
                campo: request.form.get(campo, "").strip()
                for campo in ("nome", "cpf", "telefone", "email", "endereco")
            }

            if not dados["nome"] or not dados["cpf"] or not dados["email"]:
                flash("Preencha nome, CPF e e-mail.", "erro")
                return render_template(
                    "finalizar_compra.html",
                    veiculos=veiculos,
                    total=total,
                    dados=dados,
                ), 400

            cliente = consultar(
                "SELECT id_cliente FROM clientes WHERE cpf = %s",
                (dados["cpf"],),
                uma_linha=True,
            )

            if cliente:
                id_cliente = cliente["id_cliente"]
            else:
                id_cliente = executar(
                    """
                    INSERT INTO clientes (nome, cpf, telefone, email, endereco)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (
                        dados["nome"],
                        dados["cpf"],
                        dados["telefone"] or None,
                        dados["email"],
                        dados["endereco"] or None,
                    ),
                )

            primeiro_veiculo = veiculos[0]
            return redirect(url_for(
                "realizar_pagamento",
                id_cliente=id_cliente,
                id_veiculo=primeiro_veiculo["id_veiculo"],
            ))

        return render_template(
            "finalizar_compra.html",
            veiculos=veiculos,
            total=total,
            dados=None,
        )

    except (Error, IntegrityError):
        flash("Não foi possível finalizar a compra. Verifique os dados.", "erro")
        return redirect(url_for("visualizar_carrinho"))


# ==========================================================
# PAGAMENTO - SIMULAÇÃO
# ==========================================================

@app.route("/pagamento/<int:id_cliente>/<int:id_veiculo>", methods=["GET", "POST"])
def realizar_pagamento(id_cliente, id_veiculo):

    try:
        cliente = consultar(
            """
            SELECT id_cliente, nome, cpf, email
            FROM clientes
            WHERE id_cliente = %s
            """,
            (id_cliente,),
            uma_linha=True,
        )

        veiculo = consultar(
            """
            SELECT id_veiculo, marca, modelo, ano, preco, status
            FROM veiculos
            WHERE id_veiculo = %s
            """,
            (id_veiculo,),
            uma_linha=True,
        )

        if not cliente or not veiculo:
            flash("Cliente ou veículo não encontrado.", "erro")
            return redirect(url_for("inicio"))

        if veiculo["status"] != "Disponivel":
            flash("Este veículo não está mais disponível.", "erro")
            return redirect(url_for("visualizar_carrinho"))

        if request.method == "POST":
            forma = request.form.get("forma_pagamento", "").strip()

            if forma not in ("PIX", "Cartão de crédito", "Financiamento"):
                flash("Selecione uma forma de pagamento válida.", "erro")
                return redirect(url_for(
                    "realizar_pagamento",
                    id_cliente=id_cliente,
                    id_veiculo=id_veiculo,
                ))

            dados_pagamento = {}

            if forma == "Cartão de crédito":
                numero = "".join(filter(str.isdigit, request.form.get("numero_cartao", "")))
                validade = request.form.get("validade_cartao", "").strip()
                cvc = "".join(filter(str.isdigit, request.form.get("cvc_cartao", "")))
                nome_cartao = request.form.get("nome_cartao", "").strip()

                if len(numero) < 15 or len(numero) > 16 or len(cvc) not in (3, 4) or not nome_cartao or not validade:
                    flash("Confira os dados do cartão de crédito.", "erro")
                    return render_template(
                        "pagamento.html",
                        cliente=cliente,
                        veiculo=veiculo,
                        forma=None,
                        dados_cartao={
                            "nome_cartao": nome_cartao,
                            "numero_cartao": request.form.get("numero_cartao", ""),
                            "validade_cartao": validade,
                        },
                    ), 400

                dados_pagamento = {
                    "nome_cartao": nome_cartao,
                    "cartao_final": numero[-4:],
                }

            elif forma == "PIX":
                valor_pix = f"{float(veiculo['preco']):.2f}".replace(".", "")
                dados_pagamento = {
                    "chave": "simulado@novaera.com.br",
                    "codigo_copia_cola": (
                        "00020126580014BR.GOV.BCB.PIX"
                        "0114simulado@novaera.com.br"
                        "520400005303986540"
                        + valor_pix
                        + "5802BR5925NOVA ERA MOTORS6009SAO PAULO62070503***6304SIM1"
                    ),
                }

            else:
                try:
                    entrada = Decimal(request.form.get("entrada", "0").replace(".", "").replace(",", ".") or "0")
                    parcelas = int(request.form.get("parcelas", ""))
                except (InvalidOperation, ValueError):
                    entrada = Decimal("-1")
                    parcelas = 0

                preco = Decimal(str(veiculo["preco"]))

                if entrada < 0 or entrada >= preco or parcelas not in (12, 24, 36, 48, 60):
                    flash("Informe uma entrada válida e escolha um prazo de financiamento.", "erro")
                    return render_template(
                        "pagamento.html",
                        cliente=cliente,
                        veiculo=veiculo,
                        forma=None,
                    ), 400

                principal = preco - entrada
                taxa_mensal = Decimal("0.0149")
                fator = (Decimal("1") + taxa_mensal) ** parcelas
                parcela = principal * taxa_mensal * fator / (fator - Decimal("1"))

                dados_pagamento = {
                    "entrada": entrada,
                    "parcelas": parcelas,
                    "parcela": parcela,
                    "financiado": principal,
                }

            return render_template(
                "pagamento.html",
                cliente=cliente,
                veiculo=veiculo,
                forma=forma,
                dados_pagamento=dados_pagamento,
            )

        return render_template(
            "pagamento.html",
            cliente=cliente,
            veiculo=veiculo,
            forma=None,
            dados_cartao=None,
        )

    except Error:
        flash("Não foi possível carregar a página de pagamento.", "erro")
        return redirect(url_for("visualizar_carrinho"))



# ==========================================================
# FUNCIONÁRIOS - ÁREA ADMINISTRATIVA
# ==========================================================

@app.route("/funcionarios")
@admin_required
def consultar_funcionarios():
    try:
        funcionarios = consultar(
            """
            SELECT id_funcionario, nome, cpf, telefone, email, cargo
            FROM funcionarios
            ORDER BY id_funcionario DESC
            """
        )
        return render_template("funcionarios.html", funcionarios=funcionarios)
    except Error:
        return render_template(
            "funcionarios.html",
            funcionarios=[],
            erro="Não foi possível consultar os funcionários.",
        ), 500


@app.route("/funcionarios/cadastrar", methods=["GET", "POST"])
@admin_required
def cadastrar_funcionario():
    if request.method == "GET":
        return render_template("cadastro_funcionario.html")

    dados = {
        campo: request.form.get(campo, "").strip()
        for campo in ("nome", "cpf", "telefone", "email", "cargo")
    }

    if not all(dados[campo] for campo in ("nome", "cpf", "email", "cargo")):
        flash("Preencha nome, CPF, e-mail e cargo.", "erro")
        return render_template("cadastro_funcionario.html", dados=dados), 400

    try:
        executar(
            """
            INSERT INTO funcionarios (nome, cpf, telefone, email, cargo)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (
                dados["nome"],
                dados["cpf"],
                dados["telefone"] or None,
                dados["email"],
                dados["cargo"],
            ),
        )
        flash("Funcionário cadastrado com sucesso!", "sucesso")
        return redirect(url_for("consultar_funcionarios"))
    except IntegrityError:
        flash("Esse CPF já está cadastrado para outro funcionário.", "erro")
    except Error:
        flash("Erro ao salvar o funcionário. Verifique o banco de dados.", "erro")

    return render_template("cadastro_funcionario.html", dados=dados), 400


# ==========================================================
# VENDAS - ÁREA ADMINISTRATIVA
# ==========================================================

@app.route("/vendas")
@admin_required
def consultar_vendas():
    try:
        vendas = consultar(
            """
            SELECT
                vd.id_venda,
                c.nome AS cliente,
                v.marca,
                v.modelo,
                v.preco,
                f.nome AS funcionario
            FROM vendas vd
            INNER JOIN clientes c ON c.id_cliente = vd.id_cliente
            INNER JOIN veiculos v ON v.id_veiculo = vd.id_veiculo
            INNER JOIN funcionarios f ON f.id_funcionario = vd.id_funcionario
            ORDER BY vd.id_venda DESC
            """
        )
        return render_template("vendas.html", vendas=vendas)
    except Error:
        return render_template(
            "vendas.html",
            vendas=[],
            erro="Não foi possível consultar as vendas.",
        ), 500


@app.route("/vendas/cadastrar", methods=["GET", "POST"])
@admin_required
def cadastrar_venda():
    if request.method == "GET":
        try:
            clientes = consultar(
                "SELECT id_cliente, nome FROM clientes ORDER BY nome"
            )
            veiculos = consultar(
                """
                SELECT id_veiculo, marca, modelo, preco
                FROM veiculos
                WHERE status = 'Disponivel'
                ORDER BY marca, modelo
                """
            )
            funcionarios = consultar(
                "SELECT id_funcionario, nome FROM funcionarios ORDER BY nome"
            )
            return render_template(
                "cadastro_venda.html",
                clientes=clientes,
                veiculos=veiculos,
                funcionarios=funcionarios,
            )
        except Error:
            flash("Não foi possível carregar as opções para a venda.", "erro")
            return redirect(url_for("admin"))

    conexao = None
    cursor = None

    try:
        id_cliente = int(request.form.get("id_cliente", ""))
        id_veiculo = int(request.form.get("id_veiculo", ""))
        id_funcionario = int(request.form.get("id_funcionario", ""))

        # Registra a venda e altera o estoque na mesma transação.
        conexao = conectar_mysql()
        cursor = conexao.cursor()

        cursor.execute(
            """
            SELECT status
            FROM veiculos
            WHERE id_veiculo = %s
            FOR UPDATE
            """,
            (id_veiculo,),
        )
        veiculo = cursor.fetchone()

        if not veiculo or veiculo[0] != "Disponivel":
            raise ValueError("Veículo indisponível.")

        cursor.execute(
            """
            INSERT INTO vendas (id_cliente, id_veiculo, id_funcionario)
            VALUES (%s, %s, %s)
            """,
            (id_cliente, id_veiculo, id_funcionario),
        )

        cursor.execute(
            """
            UPDATE veiculos
            SET status = 'Vendido'
            WHERE id_veiculo = %s
            """,
            (id_veiculo,),
        )

        conexao.commit()
        flash("Venda registrada com sucesso!", "sucesso")
        return redirect(url_for("consultar_vendas"))

    except (ValueError, TypeError):
        if conexao:
            conexao.rollback()
        flash("Selecione dados válidos e um veículo disponível.", "erro")
    except Error:
        if conexao:
            conexao.rollback()
        flash(
            "Não foi possível registrar a venda. Confira os cadastros e a disponibilidade do veículo.",
            "erro",
        )
    finally:
        if cursor:
            cursor.close()
        if conexao:
            conexao.close()

    return redirect(url_for("cadastrar_venda"))


# ==========================================================
# CONTATO - FORMULÁRIO PÚBLICO
# ==========================================================

@app.route("/contato", methods=["GET", "POST"])
def formulario():
    if request.method == "GET":
        return render_template("forms.html")

    dados = {
        campo: request.form.get(campo, "").strip()
        for campo in ("nome", "email", "telefone", "mensagem")
    }

    if not dados["nome"] or not dados["email"] or not dados["mensagem"]:
        flash("Preencha nome, e-mail e mensagem.", "erro")
        return render_template("forms.html", dados=dados), 400

    try:
        executar(
            """
            INSERT INTO contatos (nome, email, telefone, mensagem)
            VALUES (%s, %s, %s, %s)
            """,
            (
                dados["nome"],
                dados["email"],
                dados["telefone"] or None,
                dados["mensagem"],
            ),
        )
        flash("Mensagem enviada com sucesso!", "sucesso")
        return redirect(url_for("formulario"))
    except Error:
        flash("Não foi possível salvar sua mensagem. Tente novamente.", "erro")
        return render_template("forms.html", dados=dados), 500


# ==========================================================
# CONSULTAR CONTATOS - ÁREA ADMINISTRATIVA
# ==========================================================

@app.route("/contatos")
@admin_required
def consultar_contatos():
    try:
        contatos = consultar(
            """
            SELECT id_contato, nome, email, telefone, mensagem
            FROM contatos
            ORDER BY id_contato DESC
            """
        )
        return render_template("contatos.html", contatos=contatos)
    except Error:
        return render_template(
            "contatos.html",
            contatos=[],
            erro="Não foi possível consultar os contatos.",
        ), 500


# ==========================================================
# SISTEMA ESCOLA
# ==========================================================

@app.route("/escola")
def pagina_escola():
    return render_template("escola.html")


@app.route("/api/alunos", methods=["POST"])
def cadastrar_aluno_api():
    global proximo_aluno_id

    dados = request.get_json(silent=True) or {}
    nome = str(dados.get("nome", "")).strip()
    email = str(dados.get("email", "")).strip()
    curso = str(dados.get("curso", "")).strip()

    if not nome or not email or not curso:
        return jsonify({"mensagem": "Preencha nome, e-mail e curso."}), 400

    aluno = {
        "id": proximo_aluno_id,
        "nome": nome,
        "email": email,
        "curso": curso,
    }

    alunos.append(aluno)
    proximo_aluno_id += 1

    return jsonify({
        "mensagem": "Aluno cadastrado com sucesso!",
        "id": aluno["id"],
        "aluno": aluno,
    }), 201


@app.route("/api/alunos/<int:aluno_id>", methods=["DELETE"])
def excluir_aluno_api(aluno_id):
    for aluno in alunos:
        if aluno["id"] == aluno_id:
            alunos.remove(aluno)
            return jsonify({
                "mensagem": "Aluno excluído com sucesso!",
                "id": aluno_id,
            }), 200

    return jsonify({"mensagem": "Aluno não encontrado."}), 404


# ==========================================================
# ERRO 404
# ==========================================================

@app.errorhandler(404)
def pagina_nao_encontrada(_erro):
    return render_template(
        "mensagem.html",
        titulo="Página não encontrada",
        mensagem="O endereço acessado não existe.",
        tipo="erro",
    ), 404


# ==========================================================
# INICIAR APLICAÇÃO
# ==========================================================

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)

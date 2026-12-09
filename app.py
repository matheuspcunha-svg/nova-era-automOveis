
import os
import hmac
from functools import wraps
from decimal import Decimal, InvalidOperation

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
    session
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
    SESSION_COOKIE_SAMESITE="Lax"
)


# ==========================================================
# PROTEÇÃO DA ÁREA ADMINISTRATIVA
# ==========================================================

def admin_required(func):
    """Permite o acesso somente ao administrador autenticado."""

    @wraps(func)
    def verificar_acesso(*args, **kwargs):

        if not session.get("admin_logado"):
            flash("Faça login para acessar a área administrativa.", "erro")
            return redirect(url_for("admin_login"))

        return func(*args, **kwargs)

    return verificar_acesso


# ==========================================================
# SISTEMA ESCOLA - ARMAZENAMENTO TEMPORÁRIO
# ==========================================================

alunos = []

proximo_aluno_id = 1


# ==========================================================
# CONEXÃO COM MYSQL - NOVA ERA MOTORS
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
# LOGIN DO ADMINISTRADOR
# ==========================================================

@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():

    if session.get("admin_logado"):
        return redirect(url_for("admin"))

    if request.method == "POST":

        usuario = request.form.get("usuario", "").strip()
        senha = request.form.get("senha", "")

        usuario_correto = os.getenv("ADMIN_USER")
        senha_correta = os.getenv("ADMIN_PASSWORD")

        if not usuario_correto or not senha_correta:

            flash(
                "O acesso administrativo não foi configurado no servidor.",
                "erro"
            )

            return render_template("admin_login.html"), 503

        usuario_valido = hmac.compare_digest(
            usuario,
            usuario_correto
        )

        senha_valida = hmac.compare_digest(
            senha,
            senha_correta
        )

        if usuario_valido and senha_valida:

            session["admin_logado"] = True

            flash(
                "Acesso autorizado. Bem-vindo à área administrativa!",
                "sucesso"
            )

            return redirect(url_for("admin"))

        flash("Usuário ou senha incorretos.", "erro")

    return render_template("admin_login.html")


# ==========================================================
# SAIR DA ÁREA ADMINISTRATIVA
# ==========================================================

@app.route("/admin/logout", methods=["POST"])
@admin_required
def admin_logout():

    # Remove somente a autenticação administrativa.
    # O carrinho continua salvo na sessão.

    session.pop("admin_logado", None)

    flash("Você saiu da área administrativa.", "sucesso")

    return redirect(url_for("admin_login"))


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
            uma_linha=True
        )

    except Error:

        resumo = {
            "total_clientes": "-",
            "total_veiculos": "-",
            "total_funcionarios": "-",
            "total_vendas": "-",
            "total_contatos": "-"
        }

        flash(
            "Não foi possível carregar os indicadores do banco de dados.",
            "erro"
        )

    return render_template(
        "admin.html",
        resumo=resumo
    )


# ==========================================================
# PÁGINA INICIAL - SITE PÚBLICO
# ==========================================================

@app.route("/")
def inicio():

    veiculos = consultar(
        """
        SELECT id_veiculo, marca, modelo
        FROM veiculos
        WHERE status = 'Disponivel'
        """
    )

    ids_veiculos = {
        f"{veiculo['marca']} {veiculo['modelo']}": veiculo["id_veiculo"]
        for veiculo in veiculos
    }

    return render_template(
        "index.html",
        ids_veiculos=ids_veiculos
    )


# ==========================================================
# CLIENTES - ÁREA ADMINISTRATIVA
# ==========================================================

@app.route("/clientes")
@admin_required
def consultar_clientes():

    try:

        clientes = consultar(
            """
            SELECT
                id_cliente,
                nome,
                cpf,
                telefone,
                email,
                endereco
            FROM clientes
            ORDER BY id_cliente DESC
            """
        )

        return render_template(
            "consulta.html",
            clientes=clientes
        )

    except Error:

        return render_template(
            "consulta.html",
            clientes=[],
            erro="Não foi possível consultar os clientes."
        ), 500


@app.route("/clientes/cadastrar", methods=["GET", "POST"])
@admin_required
def cadastrar_cliente():

    if request.method == "GET":
        return render_template("cadastro_cliente.html")

    dados = {
        campo: request.form.get(campo, "").strip()
        for campo in (
            "nome",
            "cpf",
            "telefone",
            "email",
            "endereco"
        )
    }

    if not dados["nome"] or not dados["cpf"] or not dados["email"]:

        flash("Preencha nome, CPF e e-mail.", "erro")

        return render_template(
            "cadastro_cliente.html",
            dados=dados
        ), 400

    try:

        executar(
            """
            INSERT INTO clientes
            (nome, cpf, telefone, email, endereco)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (
                dados["nome"],
                dados["cpf"],
                dados["telefone"] or None,
                dados["email"],
                dados["endereco"] or None
            )
        )

        flash("Cliente cadastrado com sucesso!", "sucesso")

        return redirect(url_for("consultar_clientes"))

    except IntegrityError:

        flash(
            "Esse CPF já está cadastrado. Confira o número informado.",
            "erro"
        )

    except Error:

        flash(
            "Erro ao salvar o cliente. Verifique o banco de dados.",
            "erro"
        )

    return render_template(
        "cadastro_cliente.html",
        dados=dados
    ), 400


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
                id_veiculo,
                marca,
                modelo,
                ano,
                cor,
                placa,
                quilometragem,
                status,
                preco
            FROM veiculos
            ORDER BY id_veiculo DESC
            """
        )

        return render_template(
            "veiculos.html",
            veiculos=veiculos
        )

    except Error:

        return render_template(
            "veiculos.html",
            veiculos=[],
            erro="Não foi possível consultar os veículos."
        ), 500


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
        "Toyota Corolla": "Imagens/toyota.webp",
        "Volkswagen Nivus GTS": "Imagens/nivusgts.webp",
        "Chevrolet Tracker": "Imagens/chevrolet.webp",
        "BMW 320i M Sport": "Imagens/bmw.webp",
        "Jeep Compass Limited": "Imagens/jeep.webp",
        "Porsche Macan": "Imagens/porsche.webp",
        "Audi A4 Sedan": "Imagens/audi.webp"
    }

    try:

        veiculo = consultar(
            """
            SELECT
                id_veiculo,
                marca,
                modelo,
                ano,
                cor,
                placa,
                quilometragem,
                status,
                preco
            FROM veiculos
            WHERE CONCAT(marca, ' ', modelo) = %s
              AND status = 'Disponivel'
            LIMIT 1
            """,
            (modelo,),
            uma_linha=True
        )

        if not veiculo:

            return render_template(
                "mensagem.html",
                titulo="Veículo indisponível",
                mensagem="Esse veículo não está cadastrado no estoque ou não está disponível no momento.",
                tipo="erro"
            ), 404

        imagem = imagens.get(
            modelo,
            "Imagens/volvo.webp"
        )

        return render_template(
            "detalhe_veiculo.html",
            veiculo=veiculo,
            imagem=imagem
        )

    except Error:

        return render_template(
            "mensagem.html",
            titulo="Erro ao consultar veículo",
            mensagem="Não foi possível carregar os dados do veículo.",
            tipo="erro"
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
            total=Decimal("0.00")
        )

    try:

        placeholders = ", ".join(["%s"] * len(carrinho))

        veiculos = consultar(
            f"""
            SELECT
                id_veiculo,
                marca,
                modelo,
                ano,
                cor,
                preco
            FROM veiculos
            WHERE id_veiculo IN ({placeholders})
              AND status = 'Disponivel'
            """,
            tuple(carrinho)
        )

        total = sum(
            (
                Decimal(str(veiculo["preco"]))
                for veiculo in veiculos
            ),
            Decimal("0.00")
        )

        return render_template(
            "carrinho.html",
            veiculos=veiculos,
            total=total
        )

    except Error:

        flash("Não foi possível carregar o carrinho.", "erro")

        return redirect(url_for("inicio"))


@app.route("/carrinho/adicionar/<int:id_veiculo>", methods=["POST"])
def adicionar_carrinho(id_veiculo):

    try:

        veiculo = consultar(
            """
            SELECT
                id_veiculo,
                marca,
                modelo,
                status
            FROM veiculos
            WHERE id_veiculo = %s
            """,
            (id_veiculo,),
            uma_linha=True
        )

        if not veiculo or veiculo["status"] != "Disponivel":

            flash("Esse veículo não está disponível.", "erro")

            return redirect(url_for("inicio"))

        carrinho = session.get("carrinho", [])

        if id_veiculo not in carrinho:

            carrinho.append(id_veiculo)
            session["carrinho"] = carrinho

            flash(
                "Veículo adicionado ao carrinho!",
                "sucesso"
            )

        else:

            flash(
                "Esse veículo já está no carrinho.",
                "erro"
            )

        return redirect(url_for("visualizar_carrinho"))

    except Error:

        flash(
            "Erro ao adicionar veículo ao carrinho.",
            "erro"
        )

        return redirect(url_for("inicio"))


@app.route("/carrinho/remover/<int:id_veiculo>", methods=["POST"])
def remover_carrinho(id_veiculo):

    carrinho = session.get("carrinho", [])

    if id_veiculo in carrinho:

        carrinho.remove(id_veiculo)
        session["carrinho"] = carrinho

        flash(
            "Veículo removido do carrinho.",
            "sucesso"
        )

    return redirect(url_for("visualizar_carrinho"))


# ==========================================================
# CADASTRAR VEÍCULOS - ÁREA ADMINISTRATIVA
# ==========================================================

@app.route("/veiculos/cadastrar", methods=["GET", "POST"])
@admin_required
def cadastrar_veiculo():

    if request.method == "GET":
        return render_template("cadastro_veiculo.html")

    dados = {
        campo: request.form.get(campo, "").strip()
        for campo in (
            "marca",
            "modelo",
            "ano",
            "cor",
            "placa",
            "quilometragem",
            "status",
            "preco"
        )
    }

    try:

        ano = int(dados["ano"])
        km = int(dados["quilometragem"] or 0)
        preco = Decimal(dados["preco"].replace(",", "."))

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

        if status not in (
            "Disponivel",
            "Vendido",
            "Reservado"
        ):
            raise ValueError

        executar(
            """
            INSERT INTO veiculos
            (
                marca,
                modelo,
                ano,
                cor,
                placa,
                quilometragem,
                status,
                preco
            )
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
                preco
            )
        )

        flash(
            "Veículo cadastrado com sucesso!",
            "sucesso"
        )

        return redirect(url_for("consultar_veiculos"))

    except (ValueError, InvalidOperation):

        flash(
            "Confira ano, quilometragem, preço e os campos obrigatórios.",
            "erro"
        )

    except IntegrityError:

        flash(
            "Essa placa já está cadastrada.",
            "erro"
        )

    except Error:

        flash(
            "Erro ao salvar o veículo. Verifique a conexão com o MySQL.",
            "erro"
        )

    return render_template(
        "cadastro_veiculo.html",
        dados=dados
    ), 400


# ==========================================================
# FUNCIONÁRIOS - ÁREA ADMINISTRATIVA
# ==========================================================

@app.route("/funcionarios")
@admin_required
def consultar_funcionarios():

    try:

        funcionarios = consultar(
            """
            SELECT
                id_funcionario,
                nome,
                cpf,
                telefone,
                email,
                cargo
            FROM funcionarios
            ORDER BY id_funcionario DESC
            """
        )

        return render_template(
            "funcionarios.html",
            funcionarios=funcionarios
        )

    except Error:

        return render_template(
            "funcionarios.html",
            funcionarios=[],
            erro="Não foi possível consultar os funcionários."
        ), 500


@app.route("/funcionarios/cadastrar", methods=["GET", "POST"])
@admin_required
def cadastrar_funcionario():

    if request.method == "GET":
        return render_template("cadastro_funcionario.html")

    dados = {
        campo: request.form.get(campo, "").strip()
        for campo in (
            "nome",
            "cpf",
            "telefone",
            "email",
            "cargo"
        )
    }

    if not all(
        dados[campo]
        for campo in ("nome", "cpf", "email", "cargo")
    ):

        flash(
            "Preencha nome, CPF, e-mail e cargo.",
            "erro"
        )

        return render_template(
            "cadastro_funcionario.html",
            dados=dados
        ), 400

    try:

        executar(
            """
            INSERT INTO funcionarios
            (nome, cpf, telefone, email, cargo)
            VALUES (%s, %s, %s, %s, %s)
            """,
            (
                dados["nome"],
                dados["cpf"],
                dados["telefone"] or None,
                dados["email"],
                dados["cargo"]
            )
        )

        flash(
            "Funcionário cadastrado com sucesso!",
            "sucesso"
        )

        return redirect(url_for("consultar_funcionarios"))

    except IntegrityError:

        flash(
            "Esse CPF já está cadastrado para outro funcionário.",
            "erro"
        )

    except Error:

        flash(
            "Erro ao salvar o funcionário. Verifique o banco de dados.",
            "erro"
        )

    return render_template(
        "cadastro_funcionario.html",
        dados=dados
    ), 400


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
            INNER JOIN clientes c
                ON c.id_cliente = vd.id_cliente
            INNER JOIN veiculos v
                ON v.id_veiculo = vd.id_veiculo
            INNER JOIN funcionarios f
                ON f.id_funcionario = vd.id_funcionario
            ORDER BY vd.id_venda DESC
            """
        )

        return render_template(
            "vendas.html",
            vendas=vendas
        )

    except Error:

        return render_template(
            "vendas.html",
            vendas=[],
            erro="Não foi possível consultar as vendas."
        ), 500


@app.route("/vendas/cadastrar", methods=["GET", "POST"])
@admin_required
def cadastrar_venda():

    if request.method == "GET":

        try:

            clientes = consultar(
                """
                SELECT id_cliente, nome
                FROM clientes
                ORDER BY nome
                """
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
                """
                SELECT id_funcionario, nome
                FROM funcionarios
                ORDER BY nome
                """
            )

            return render_template(
                "cadastro_venda.html",
                clientes=clientes,
                veiculos=veiculos,
                funcionarios=funcionarios
            )

        except Error:

            flash(
                "Não foi possível carregar as opções para a venda.",
                "erro"
            )

            return redirect(url_for("admin"))

    try:

        id_cliente = int(request.form.get("id_cliente", ""))
        id_veiculo = int(request.form.get("id_veiculo", ""))
        id_funcionario = int(request.form.get("id_funcionario", ""))

        executar(
            """
            INSERT INTO vendas
            (id_cliente, id_veiculo, id_funcionario)
            VALUES (%s, %s, %s)
            """,
            (
                id_cliente,
                id_veiculo,
                id_funcionario
            )
        )

        executar(
            """
            UPDATE veiculos
            SET status = 'Vendido'
            WHERE id_veiculo = %s
            """,
            (id_veiculo,)
        )

        flash(
            "Venda registrada com sucesso!",
            "sucesso"
        )

        return redirect(url_for("consultar_vendas"))

    except (ValueError, TypeError):

        flash(
            "Selecione cliente, veículo e funcionário.",
            "erro"
        )

    except Error:

        flash(
            "Não foi possível registrar a venda. Confira os cadastros e a disponibilidade do veículo.",
            "erro"
        )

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
        for campo in (
            "nome",
            "email",
            "telefone",
            "mensagem"
        )
    }

    if (
        not dados["nome"]
        or not dados["email"]
        or not dados["mensagem"]
    ):

        flash(
            "Preencha nome, e-mail e mensagem.",
            "erro"
        )

        return render_template(
            "forms.html",
            dados=dados
        ), 400

    try:

        executar(
            """
            INSERT INTO contatos
            (nome, email, telefone, mensagem)
            VALUES (%s, %s, %s, %s)
            """,
            (
                dados["nome"],
                dados["email"],
                dados["telefone"] or None,
                dados["mensagem"]
            )
        )

        flash(
            "Mensagem enviada com sucesso!",
            "sucesso"
        )

        return redirect(url_for("formulario"))

    except Error:

        flash(
            "Não foi possível salvar sua mensagem. Tente novamente.",
            "erro"
        )

        return render_template(
            "forms.html",
            dados=dados
        ), 500


# ==========================================================
# CONSULTAR CONTATOS - ÁREA ADMINISTRATIVA
# ==========================================================

@app.route("/contatos")
@admin_required
def consultar_contatos():

    try:

        contatos = consultar(
            """
            SELECT
                id_contato,
                nome,
                email,
                telefone,
                mensagem
            FROM contatos
            ORDER BY id_contato DESC
            """
        )

        return render_template(
            "contatos.html",
            contatos=contatos
        )

    except Error:

        return render_template(
            "contatos.html",
            contatos=[],
            erro="Não foi possível consultar os contatos."
        ), 500


# ==========================================================
# SISTEMA ESCOLA - PÁGINA
# ==========================================================

@app.route("/escola")
def pagina_escola():

    return render_template("escola.html")


# ==========================================================
# SISTEMA ESCOLA - CADASTRAR ALUNO
# ==========================================================

@app.route("/api/alunos", methods=["POST"])
def cadastrar_aluno_api():

    global proximo_aluno_id

    dados = request.get_json(silent=True) or {}

    nome = str(dados.get("nome", "")).strip()
    email = str(dados.get("email", "")).strip()
    curso = str(dados.get("curso", "")).strip()

    if not nome or not email or not curso:

        return jsonify({
            "mensagem": "Preencha nome, e-mail e curso."
        }), 400

    aluno = {
        "id": proximo_aluno_id,
        "nome": nome,
        "email": email,
        "curso": curso
    }

    alunos.append(aluno)

    proximo_aluno_id += 1

    return jsonify({
        "mensagem": "Aluno cadastrado com sucesso!",
        "id": aluno["id"],
        "aluno": aluno
    }), 201


# ==========================================================
# SISTEMA ESCOLA - EXCLUIR ALUNO
# ==========================================================

@app.route("/api/alunos/<int:aluno_id>", methods=["DELETE"])
def excluir_aluno_api(aluno_id):

    for aluno in alunos:

        if aluno["id"] == aluno_id:

            alunos.remove(aluno)

            return jsonify({
                "mensagem": "Aluno excluído com sucesso!",
                "id": aluno_id
            }), 200

    return jsonify({
        "mensagem": "Aluno não encontrado."
    }), 404


# ==========================================================
# ERRO 404
# ==========================================================

@app.errorhandler(404)
def pagina_nao_encontrada(_erro):

    return render_template(
        "mensagem.html",
        titulo="Página não encontrada",
        mensagem="O endereço acessado não existe.",
        tipo="erro"
    ), 404


# ==========================================================
# INICIAR APLICAÇÃO
# ==========================================================

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)
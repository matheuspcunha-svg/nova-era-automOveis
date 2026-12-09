
// ==================================================
// SISTEMA ESCOLA - CADASTRO E EXCLUSÃO DE ALUNOS
// ==================================================


// ==================================================
// 1. CADASTRAR ALUNO - POST
// ==================================================

const formCadastro = document.getElementById("formCadastro");

formCadastro.addEventListener("submit", async function(event) {

    // Impede o recarregamento da página
    event.preventDefault();

    // Captura os valores dos campos
    const nome = document.getElementById("nome").value.trim();
    const email = document.getElementById("email").value.trim();
    const curso = document.getElementById("curso").value.trim();

    const mensagem = document.getElementById("mensagemCadastro");

    // Validação no navegador
    if (!nome || !email || !curso) {
        mensagem.textContent = "Preencha todos os campos!";
        mensagem.style.color = "#ff5555";
        return;
    }

    try {

        // Envia os dados para o Python usando POST
        const resposta = await fetch("/api/alunos", {

            method: "POST",

            headers: {
                "Content-Type": "application/json"
            },

            body: JSON.stringify({
                nome: nome,
                email: email,
                curso: curso
            })

        });

        // Recebe a resposta da API
        const dados = await resposta.json();

        // Mostra a mensagem recebida
        if (resposta.ok) {

            mensagem.textContent =
                dados.mensagem + " ID do aluno: " + dados.id;

            mensagem.style.color = "#4caf50";

            // Limpa os campos somente após sucesso
            formCadastro.reset();

        } else {

            mensagem.textContent = dados.mensagem;
            mensagem.style.color = "#ff5555";

        }

    } catch (erro) {

        mensagem.textContent =
            "Erro ao conectar com o servidor.";

        mensagem.style.color = "#ff5555";

        console.error("Erro no cadastro:", erro);

    }

});


// ==================================================
// 2. EXCLUIR ALUNO - DELETE
// ==================================================

const formExclusao = document.getElementById("formExclusao");

formExclusao.addEventListener("submit", async function(event) {

    // Impede o recarregamento da página
    event.preventDefault();

    const campoId = document.getElementById("idAluno");
    const id = Number(campoId.value);

    const mensagem = document.getElementById("mensagemExclusao");

    // Verifica se o ID é um número inteiro positivo
    if (!Number.isInteger(id) || id <= 0 || campoId.value.trim() === "") {

        mensagem.textContent = "Informe um ID válido.";
        mensagem.style.color = "#ff5555";

        return;
    }

    // Solicita confirmação antes da exclusão
    const confirmar = confirm(
        "Tem certeza que deseja excluir o aluno de ID " + id + "?"
    );

    // Se cancelar, nenhuma requisição será enviada
    if (!confirmar) {
        return;
    }

    try {

        // Envia a requisição DELETE para o Python
        const resposta = await fetch("/api/alunos/" + id, {

            method: "DELETE"

        });

        // Recebe a resposta da API
        const dados = await resposta.json();

        // Apresenta o resultado
        mensagem.textContent = dados.mensagem;

        if (resposta.ok) {

            mensagem.style.color = "#4caf50";

            // Limpa o campo após a exclusão bem-sucedida
            formExclusao.reset();

        } else {

            mensagem.style.color = "#ff5555";

        }

    } catch (erro) {

        mensagem.textContent =
            "Erro ao conectar com o servidor.";

        mensagem.style.color = "#ff5555";

        console.error("Erro na exclusão:", erro);

    }

});

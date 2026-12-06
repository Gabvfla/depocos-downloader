# DePoços Downloader

Aplicativo desktop em Python/PyQt5 para baixar vídeos individuais e converter áudio para MP3. Interface inspirada no Poços Hub, mantendo o projeto original.

## Executar

Windows 10/11, Python 3.10 ou superior. Na pasta do projeto:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python DePocosDownloader.py
```

FFmpeg e FFprobe são necessários e já estão neste repositório. São procurados ao lado do código/executável e no PATH. Para o YouTube, instale Node.js 22+ ou Deno conforme a [documentação do yt-dlp](https://github.com/yt-dlp/yt-dlp/wiki/EJS). O aplicativo detecta e habilita esses runtimes automaticamente. O pacote `yt-dlp[default]` inclui o solver EJS.

## Usar

1. Cole o link completo de um vídeo ou de um Pin público do Pinterest (incluindo links pin.it). Pins individuais de imagem são salvos no formato da imagem; pins de vídeo usam o fluxo de vídeo ou MP3. “Ver detalhes” consulta título, autor e duração sem baixar.
2. Escolha “Vídeo / imagem” ou “Áudio MP3”. Em “Opções”, você pode trocar a pasta e ajustar a qualidade máxima do vídeo.
3. Clique em “Baixar mídia” ou “Baixar MP3”. Enter no campo do link também inicia o download.
4. Ao terminar, o painel de downloads mostra o arquivo. Clique no nome para abrir, arraste para anexar ou clique na pasta para selecioná-lo no Explorador. O botão de seta no topo reabre a lista dos três downloads recentes. Arquivos removidos ou movidos desaparecem do painel.

No Windows, **Alt+O** traz o downloader para a frente. Se houver um link copiado,
ele aparece no campo de download. Em **Opções → Atalho global**, você pode escolher
outra combinação para abrir o aplicativo. O mesmo ajuste está no menu da bandeja.
O aplicativo precisa estar em execução. Esc ou × recolhem a janela para a bandeja.
Use **Iniciar com o Windows** para alterar a inicialização em segundo plano.

## Atualizações

A partir da versão 1.4.1, o aplicativo só consulta o GitHub quando você clica
com o botão direito no ícone da bandeja e escolhe **Verificar atualizações…**.
Se houver uma versão nova, ele baixa o pacote, confere o SHA-256 e testa o
executável. A janela exibe o progresso e eventuais erros. Ao terminar, clique em **Reiniciar agora** ou feche a janela de atualizações e recolha o aplicativo para aplicar quando estiver ocioso.

Para distribuir uma atualização, aumente `VERSION` em `updates.py` e publique
uma release estável mais recente com tag `vX.Y.Z`. Anexe o ZIP
`DePocosDownloader-vX.Y.Z-windows-x64.zip` com a pasta `DePocosDownloader`
contendo o executável e `_internal`. Quem usa 1.3.0 ou anterior precisa
instalar uma versão com o atualizador uma vez.

Aceita links diretos de mídia e páginas de vídeo ou áudio em plataformas como
YouTube, Vimeo, Dailymotion, TikTok, Instagram, Reddit e SoundCloud, conforme
o [suporte do yt-dlp](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md).
Para fontes apenas de áudio, escolha **Áudio MP3**. Os links são processados
localmente pelo aplicativo.

Vídeo dá prioridade às opções que informam uma resolução dentro do limite escolhido, com preferência por H.264/AAC. Quando a fonte não informa resolução, o arquivo pode ser salvo na qualidade original. Arquivos separados são unidos em MKV para aceitar os codecs disponíveis. Os nomes incluem o ID para evitar colisão entre títulos iguais. Use links de itens individuais.

Cancelar é cooperativo: aguarda a próxima resposta de rede ou o fim de um subprocesso do FFmpeg. Fechar a janela solicita cancelamento e só fecha depois que a thread termina. Arquivos parciais podem permanecer para retomada.

## Atualizar o motor

```powershell
.venv\Scripts\python -m pip install --upgrade "yt-dlp[default,curl-cffi]"
```

Ou execute `atualizar.bat` no ambiente de desenvolvimento. Para distribuir a nova versão do motor, gere o pacote e publique a release. Em caso de erro de login, região ou bloqueio da plataforma, consulte “Diagnóstico” no painel de atividade.

## Gerar executável

Execute `build.bat` após criar o ambiente e instalar as dependências. O script instala o PyInstaller nesse ambiente e gera `dist/DePocosDownloader/DePocosDownloader.exe`. Distribua a pasta inteira. FFmpeg, FFprobe e o solver EJS são incluídos. Node/Deno deve estar instalado na máquina de destino.

## Testes

```powershell
.venv\Scripts\python -m pip install pytest
.venv\Scripts\python -m pytest tests -q
```

Testes de validação, resolução, dependências, progresso, cancelamento e falha de download não dependem da rede. Testes reais dependem da disponibilidade das plataformas.

## Estrutura

- `DePocosDownloader.py`: interface, preferências e ciclo de vida das threads.
- `downloader.py`: opções do yt-dlp, detecção de dependências e worker.
- `DESIGN.md`: identidade visual e decisões.
- `tests/`: testes de regressão.

Use com conteúdo que você tem autorização para baixar. Autoria original: GabrielDePoços. Esta atualização não altera a licença dos componentes de terceiros; verifique os termos de distribuição de FFmpeg, Qt e yt-dlp ao redistribuir binários.

@echo off
setlocal EnableExtensions DisableDelayedExpansion
title Robo MAPFRE - demonstracao local
echo Robo MAPFRE - demonstracao com dados ficticios
echo O envio que aparece nesta janela e simulado.
echo.

pushd "%~dp0" || goto :pasta_invalida
if not exist "webhook_mapfre.py" goto :extrair
if not exist "bot_mapfre.py" goto :extrair

if exist ".venv\Scripts\python.exe" (
    set "interpretador=.venv\Scripts\python.exe"
    goto :dependencias
)
py -3 -I -c "import sys; sys.exit(sys.version_info[:2] < (3, 12))" >nul 2>&1
if not errorlevel 1 (
    set "interpretador=py -3"
    goto :dependencias
)
python -I -c "import sys; sys.exit(sys.version_info[:2] < (3, 12))" >nul 2>&1
if errorlevel 1 goto :sem_python
set "interpretador=python"

:dependencias
%interpretador% -I -c "import pypdf,sys; sys.exit(sys.version_info[:2] < (3,12))" >nul 2>&1
if errorlevel 1 goto :sem_dependencia

:menu
echo.
echo Escolha uma opcao:
echo   1 - Envio normal
echo   2 - Timeout com aceite do provedor
echo   3 - Timeout sem aceite do provedor
echo   4 - Rodar todos os testes
echo   5 - Gerar e abrir o email de exemplo
echo   0 - Sair
choice /c 123450 /n /m "Pressione 1, 2, 3, 4, 5 ou 0: "
if errorlevel 255 goto :erro_menu
if errorlevel 6 goto :sair
if errorlevel 5 goto :email
if errorlevel 4 goto :testes
if errorlevel 3 goto :sem_aceite
if errorlevel 2 goto :com_aceite
if not errorlevel 1 goto :sair
set "cenario=normal"
set "opcao="
goto :preparar

:com_aceite
set "cenario=timeout-com-aceite"
set "opcao=--timeout-provedor"
goto :preparar

:sem_aceite
set "cenario=timeout-sem-aceite"
set "opcao=--timeout-sem-aceite"

:preparar
set "pasta=demonstracoes\%cenario%-%RANDOM%-%RANDOM%"
if exist "%pasta%" goto :preparar
mkdir "%pasta%" || goto :sem_escrita
echo Executando: %cenario%
echo.
%interpretador% -B "webhook_mapfre.py" --caixa "%pasta%\caixa.sqlite3" %opcao%
if errorlevel 1 goto :erro_demo
echo.
echo Demonstracao concluida: %cenario%.
echo Os bancos locais desta rodada estao em "%pasta%".
goto :menu

:email
set "pasta=demonstracoes\email-%RANDOM%-%RANDOM%"
if exist "%pasta%" goto :email
mkdir "%pasta%" || goto :sem_escrita
%interpretador% -B "bot_mapfre.py" --caixa "%pasta%\caixa.sqlite3" --eml "%pasta%\email-mapfre.eml"
if errorlevel 1 goto :erro_demo
echo.
echo Email gerado com os sete campos e quatro anexos ficticios.
echo Arquivo: "%CD%\%pasta%\email-mapfre.eml"
echo Abrindo no aplicativo padrao do Windows...
%interpretador% -B -c "import os,sys; os.startfile(sys.argv[1])" "%CD%\%pasta%\email-mapfre.eml" 2>nul
if errorlevel 1 echo Escolha um aplicativo para arquivos .eml e abra o arquivo indicado acima.
goto :menu

:testes
echo.
echo Executando a suite local. O resultado de cada teste aparece abaixo.
%interpretador% -B -m unittest -v test_bot_mapfre test_webhook_mapfre test_queda_reconciliacao test_contrato_crm
if errorlevel 1 goto :erro_testes
echo.
echo Resultado: todos os testes passaram.
goto :menu

:erro_testes
echo.
echo Resultado: a suite falhou. Veja acima o teste ou erro que impediu a aprovacao.
goto :menu

:sair
popd
exit /b 0

:erro_menu
echo Nao foi possivel ler a opcao do menu.
goto :falha

:extrair
echo Extraia todo o ZIP e abra este arquivo na pasta extraida.
goto :falha

:sem_python
echo Para executar, instale Python 3.12 ou superior para Windows.
echo Depois, abra este arquivo novamente.
goto :falha

:sem_dependencia
echo Instale as dependencias conforme o README.md e abra este arquivo novamente.
goto :falha

:sem_escrita
echo Extraia o ZIP em uma pasta onde voce possa criar arquivos.
goto :falha

:erro_demo
echo A demonstracao parou. Consulte a mensagem acima.
:falha
set "resultado=1"
:fim
popd
goto :fechar

:pasta_invalida
echo Nao foi possivel acessar a pasta da demonstracao.
set "resultado=1"
:fechar
echo.
echo Pressione uma tecla para fechar.
pause >nul
exit /b %resultado%

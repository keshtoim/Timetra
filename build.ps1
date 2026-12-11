# Сборка одного файла dist\Timetra.exe.
.\.venv\Scripts\python.exe -m pip install --quiet --disable-pip-version-check -e ".[dev]"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean Timetra.spec
exit $LASTEXITCODE

# Activa los hooks versionados del repositorio (escaneo de secretos en cada commit).
git config core.hooksPath .githooks
Write-Host "Hooks activados: core.hooksPath = .githooks"

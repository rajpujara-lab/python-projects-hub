@ECHO OFF
set "MAVEN_PROJECT_DIR=%~dp0"
set "MAVEN_HOME=%MAVEN_PROJECT_DIR%.mvn\apache-maven-3.9.9"
if not exist "%MAVEN_HOME%\bin\mvn.cmd" (
    set "MAVEN_ZIP=%TEMP%\apache-maven-3.9.9-bin.zip"
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Add-Type -AssemblyName System.IO.Compression.FileSystem; $dest=$env:MAVEN_PROJECT_DIR+'.mvn'; if(-not (Test-Path $dest)){New-Item -ItemType Directory -Force -Path $dest|Out-Null}; Invoke-WebRequest -Uri 'https://repo.maven.apache.org/maven2/org/apache/maven/apache-maven/3.9.9/apache-maven-3.9.9-bin.zip' -OutFile $env:MAVEN_ZIP; [System.IO.Compression.ZipFile]::ExtractToDirectory($env:MAVEN_ZIP,$dest)"
)
call "%MAVEN_HOME%\bin\mvn.cmd" %*

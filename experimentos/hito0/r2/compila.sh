#!/usr/bin/env bash
# taller.exe: la app de prueba. csc necesita la marca UTF-8 al principio.
printf '\xEF\xBB\xBF' | cat - taller.cs > t2.cs
/c/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe -nologo -target:winexe -out:taller.exe t2.cs

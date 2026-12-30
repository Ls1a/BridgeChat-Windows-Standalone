#Requires -Version 7.2
# Publisher only. A persistent, user-scoped non-exportable Windows CNG key.
param([Parameter(Mandatory)][ValidateSet('Initialize','Public','Fixture','Manifest')][string] $Action)
$ErrorActionPreference='Stop'
if (-not $IsWindows) { throw 'Windows CNG required.' }
$name='BridgeChat-Windows-Standalone-Release-2026-12'
$provider=[System.Security.Cryptography.CngProvider]::MicrosoftSoftwareKeyStorageProvider
$exists=[System.Security.Cryptography.CngKey]::Exists($name,$provider)
if ($Action -eq 'Initialize') {
    if ($exists) { throw 'Signing key already exists. Use Public to read the public key.' }
    $cfg=[System.Security.Cryptography.CngKeyCreationParameters]::new()
    $cfg.Provider=$provider
    $cfg.ExportPolicy=[System.Security.Cryptography.CngExportPolicies]::None
    $cfg.KeyUsage=[System.Security.Cryptography.CngKeyUsages]::Signing
    $cfg.Parameters.Add([System.Security.Cryptography.CngProperty]::new('Length',[BitConverter]::GetBytes([int]3072),0))
    $key=[System.Security.Cryptography.CngKey]::Create([System.Security.Cryptography.CngAlgorithm]::Rsa,$name,$cfg)
} else {
    if (-not $exists) { throw 'No configured BridgeChat signing key for this Windows account.' }
    $key=[System.Security.Cryptography.CngKey]::Open($name,$provider)
}
try {
    $rsa=[System.Security.Cryptography.RSACng]::new($key)
    if ($rsa.KeySize -ne 3072 -or $key.ExportPolicy -ne 0 -or $key.IsMachineKey) { throw 'Unexpected signing key policy.' }
    if ($Action -in @('Initialize','Public')) {
        [Console]::WriteLine($rsa.ExportSubjectPublicKeyInfoPem())
    } else {
        if ($Action -eq 'Fixture') {
            $bytes=[Text.Encoding]::ASCII.GetBytes("BridgeChat update verification fixture v1`n")
        } else {
            $stream=[Console]::OpenStandardInput()
            $buffer=[byte[]]::new(32769)
            $read=0
            while ($read -lt $buffer.Length -and ($count=$stream.Read($buffer,$read,$buffer.Length-$read)) -gt 0) { $read+=$count }
            if ($read -lt 1 -or $read -ge $buffer.Length) { throw 'Invalid manifest size.' }
            [byte[]]$bytes=$buffer[0..($read-1)]
            $doc=[Text.Encoding]::UTF8.GetString($bytes) | ConvertFrom-Json -AsHashtable
            if ($doc.project -cne 'Ls1a/BridgeChat-Windows-Standalone' -or $doc.schema -ne 1 -or $doc.platform -cne 'win-x64' -or
                $doc.version -cnotmatch '^[0-9]+\.[0-9]+\.[0-9]+$' -or $doc.backend -cnotmatch '^[0-9a-f]{64}$') { throw 'Invalid project or release format.' }
            foreach ($asset in @('BridgeChat-UI.zip','BridgeChat-Windows-x64-Setup.exe')) {
                if ($doc.files[$asset].sha256 -cnotmatch '^[0-9a-f]{64}$' -or $doc.files[$asset].size -lt 1) { throw 'Invalid release asset.' }
            }
        }
        $sig=$rsa.SignData($bytes,[System.Security.Cryptography.HashAlgorithmName]::SHA256,[System.Security.Cryptography.RSASignaturePadding]::Pkcs1)
        [Console]::WriteLine([Convert]::ToBase64String($sig))
    }
} finally {
    if ($rsa) { $rsa.Dispose() }
    $key.Dispose()
}

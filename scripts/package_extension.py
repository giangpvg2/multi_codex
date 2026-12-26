#!/usr/bin/env python3
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
meta = json.loads((ROOT / 'vscode-extension/package.json').read_text())
manifest = f'''<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011">
 <Metadata>
  <Identity Language="en-US" Id="{meta['name']}" Version="{meta['version']}" Publisher="{meta['publisher']}" />
  <DisplayName>{meta['displayName']}</DisplayName>
  <Description xml:space="preserve">Local account manager for Codex</Description>
  <Tags>codex</Tags><Categories>Other</Categories><GalleryFlags>Public</GalleryFlags>
  <Properties><Property Id="Microsoft.VisualStudio.Code.Engine" Value="^1.96.0" />
   <Property Id="Microsoft.VisualStudio.Code.ExtensionDependencies" Value="" />
   <Property Id="Microsoft.VisualStudio.Code.ExtensionPack" Value="" />
   <Property Id="Microsoft.VisualStudio.Code.LocalizedLanguages" Value="" />
   <Property Id="Microsoft.VisualStudio.Code.EnabledApiProposals" Value="" />
   <Property Id="Microsoft.VisualStudio.Code.ExecutesCode" Value="true" />
  </Properties>
 </Metadata>
 <Installation><InstallationTarget Id="Microsoft.VisualStudio.Code" /></Installation>
 <Dependencies />
 <Assets><Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true" /></Assets>
</PackageManifest>'''
content_types = '''<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
 <Default Extension="json" ContentType="application/json" />
 <Default Extension="js" ContentType="application/javascript" />
 <Default Extension="vsixmanifest" ContentType="text/xml" />
 <Default Extension="md" ContentType="text/markdown" />
</Types>'''
output = ROOT / 'codex-account-switcher-local.vsix'
with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as archive:
    archive.writestr('extension.vsixmanifest', manifest)
    archive.writestr('[Content_Types].xml', content_types)
    for file in (ROOT / 'vscode-extension').iterdir():
        if file.is_file():
            archive.write(file, 'extension/' + file.name)
print(output)

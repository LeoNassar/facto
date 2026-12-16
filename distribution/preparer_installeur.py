"""Build an explicitly private installer without including accounting data."""
from pathlib import Path
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'facto'))
from core import company_data
from provisioning import PRESET_NAME


def prepare(application, company_file, stage, compiler, bootstrapper, output, name, version):
    application, stage, output = application.resolve(), stage.resolve(), output.resolve()
    compiler, bootstrapper = compiler.resolve(), bootstrapper.resolve()
    if not (application/'Facto.exe').is_file() or not (application/'_internal').is_dir():
        raise ValueError('Application Windows compilée manquante.')
    if stage.exists() or (output/(name+'.exe')).exists():
        raise ValueError('Utilisez des emplacements de préparation et de sortie libres.')
    if stage.is_relative_to(application) or application.is_relative_to(stage):
        raise ValueError('Le dossier de préparation doit être distinct de l’application.')
    if not re.fullmatch(r'[A-Za-z0-9._-]+', name) or not re.fullmatch(r'\d+\.\d+\.\d+', version):
        raise ValueError('Nom ou version d’installeur invalide.')
    for item in application.rglob('*'):
        if item.is_symlink() or (hasattr(item,'is_junction') and item.is_junction()):
            raise ValueError('La livraison ne doit pas contenir de liens.')
        if item.suffix.lower() in {'.sqlite3','.db'} or item.name in {'preferences.json',PRESET_NAME} or item.name in {'.facto','Donnees'}:
            raise ValueError('L’application source doit être une distribution générique vide.')
    value=json.loads(company_file.read_text(encoding='utf-8-sig'))
    company=company_data(value['company'])
    if value.get('schema')!=1 or not company['name'] or len(company['siren'])!=9:
        raise ValueError('Coordonnées d’entreprise invalides.')
    stage.mkdir(parents=True)
    target=stage/'application';shutil.copytree(application,target)
    (target/'Facto-admin.cmd').unlink(missing_ok=True)  # Le mode admin sert au PC qui aide, pas au PC principal.
    preset={'schema':1,'company':company}
    (target/PRESET_NAME).write_text(json.dumps(preset,ensure_ascii=False,indent=2),encoding='utf8')
    guide=('FACTO - INSTALLATION PERSONNELLE POUR '+company['name']+'\n\n'
           '1. Fermez Facto s’il est déjà ouvert. Lancez l’installeur et cliquez sur Installer.\n'
           '2. Ouvrez Facto depuis son raccourci sur le Bureau ou dans le menu Démarrer.\n'
           '3. Choisissez votre dossier de documents. Dans un nouvel espace, les coordonnées\n'
           '   de l’entreprise sont déjà renseignées dans Mon entreprise.\n'
           '4. Vérifiez les coordonnées avant la première facture. Les coordonnées bancaires\n'
           '   absentes de la fiche source restent à compléter.\n\n'
           'Cette version contient les coordonnées de votre entreprise.\n'
           'Les clients, factures, paiements et documents de l’ordinateur de préparation\n'
           'ne sont pas inclus. Un dossier de données existant reste conservé.\n'
           'Les mises à jour et la désinstallation conservent vos dossiers de documents.\n\n'
           'Windows 10/11 64 bits. Microsoft WebView2 est installé au besoin ; cette étape\n'
           'nécessite Internet. Facto utilise ensuite uniquement les données locales.\n')
    (target/'LISEZ-MOI.txt').write_text(guide,encoding='utf8')
    manifest=target/'manifeste.json'
    metadata=json.loads(manifest.read_text(encoding='utf8')) if manifest.exists() else {}
    metadata.update(version=version,preloaded_data=False,preloaded_company=True,
                    company_name=company['name'],database_counts={})
    metadata['files_sha256']={p.relative_to(target).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
                              for p in target.rglob('*') if p.is_file() and p.name!='manifeste.json'}
    manifest.write_text(json.dumps(metadata,ensure_ascii=False,indent=2),encoding='utf8')
    output.mkdir(parents=True,exist_ok=True)
    subprocess.run([str(compiler),'/Qp','/DAppSource='+str(target),'/DOutputDirectory='+str(output),
                    '/DSetupBaseName='+name,'/DAppVersion='+version,'/DBootstrapper='+str(bootstrapper),
                    str(ROOT/'distribution/Facto-installer.iss')],check=True)
    installer=output/(name+'.exe')
    digest=hashlib.sha256(installer.read_bytes()).hexdigest()
    installer.with_suffix('.exe.sha256').write_text(digest+'  '+installer.name+'\n',encoding='ascii')
    (output/'LIRE-MOI-INSTALLATION.txt').write_text(guide,encoding='utf8')
    print(json.dumps({'installer':str(installer),'bytes':installer.stat().st_size,'sha256':digest,
                      'company':company['name'],'accounting_data_included':False},ensure_ascii=False))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    for flag in ('application','company-file','stage','compiler','bootstrapper','output'):
        parser.add_argument('--'+flag,type=Path,required=True)
    parser.add_argument('--name',required=True);parser.add_argument('--version',required=True)
    args=parser.parse_args()
    prepare(args.application,args.company_file,args.stage,args.compiler,args.bootstrapper,args.output,args.name,args.version)

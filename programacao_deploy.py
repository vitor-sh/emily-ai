"""Publicação confiável de uma sessão já aplicada; executada fora do chat."""
import json
import os
from pathlib import Path
import sys


def deploy(session_file):
    data=json.loads(Path(session_file).read_text())
    root=Path(data['projeto']);sys.path.insert(0,str(root))
    files=data['aplicacao']['arquivos']
    if os.getenv('EMILY_RUNTIME_CLOUD')=='1':
        # Na Oracle: o código já está no git (o PC puxa ao ligar); só o APK sai daqui.
        import codigo_oracle
        if any(name.startswith('EmilyAPP2/') for name in files):
            import importlib.util
            spec=importlib.util.spec_from_file_location('emily_apk_publish',root/'EmilyAPP2/publicar_atualizacao.py')
            module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
            module.publicar()
        print('Registrado para o PC:',codigo_oracle.registrar('Emily: publicação '+data['id'][:8]),flush=True)
        print('Publicação concluída. O PC recebe o código ao ligar; o APK está disponível para atualizar.',flush=True)
        return
    desktop=[name for name in files if not name.startswith(('EmilyAPP2/','tests/','testes/'))]
    if desktop:
        from publicar_windows_codigo import publicar, arquivos_publicaveis, DEST
        allowed={p.relative_to(root).as_posix() for p in arquivos_publicaveis(root)}
        selected=[name for name in desktop if name in allowed]
        old=json.loads((DEST/'latest.json').read_text())
        removed=[name for name in desktop if not (root/name).exists() and name in old.get('files',{})]
        if selected:
            path=publicar(int(old['version'])+1,old['installer'],root=root,selecionar=selected,retirar=removed)
            print('Código PC publicado:',path.name,flush=True)
            # O Windows busca atualização na Oracle (o Fedora está desligado
            # quando ele roda). Sem o espelho, a correção nunca chega lá.
            try:
                from publicar_windows_oracle import publicar_codigo
                print('Código Windows na Oracle:',publicar_codigo()['version'],flush=True)
            except Exception as exc:  # noqa: BLE001
                print(f'AVISO: código Windows não chegou à Oracle ({type(exc).__name__}: {exc}). '
                      'Rode python3 publicar_windows_oracle.py --so-codigo.',flush=True)
        elif removed:
            raise ValueError('Publicação só de remoções exige incluir um arquivo de código existente.')
        else:
            print('Alterações não pertencem ao pacote PC (por exemplo documentação/testes).',flush=True)
    if any(name.startswith('EmilyAPP2/') for name in files):
        import importlib.util
        spec=importlib.util.spec_from_file_location('emily_apk_publish',root/'EmilyAPP2/publicar_atualizacao.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        module.publicar()
    print('Publicação concluída. Python entra em vigor após reiniciar; o APK está disponível para atualizar.',flush=True)


if __name__=='__main__':deploy(sys.argv[1])

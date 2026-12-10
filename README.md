# BIDHU — Big Data of the Huge Universe

Ferramenta web para detectar pares de galáxias candidatos a colisão a partir
de um catálogo com `objID, ra, dec` (por exemplo, do Sloan Digital Sky Survey).
Desenvolvida como Trabalho de Conclusão de Curso em Ciência da Computação
(UFAL, Campus Arapiraca, 2015): *BIGDHU: Implementação de Ferramenta para
Detecção de Galáxias em Colisão*, de Walysson Vital Barbosa.

Duas galáxias formam um par quando a separação angular entre elas é de no
máximo 1 minuto de arco.

## Como executar

Requer Python 3.10 ou mais recente.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver
```

Abra http://127.0.0.1:8000/ e use **Galaxies → Import**. O arquivo
`data/sample_100_galaxies.csv` traz as 100 galáxias do Estudo de Caso 02 do
TCC; importá-lo com "Import & Check for Pairs" produz os 17 pares da Tabela 6.

Para acessar `/admin/`, crie um usuário com `python manage.py createsuperuser`.

## Formato do catálogo

CSV com uma galáxia por linha: `objID,ra,dec`, com `ra` e `dec` em graus.
Cabeçalho, a linha `#Table1` do SkyServer, linhas em branco e colunas extras
são aceitos. Linhas inválidas ou repetidas são ignoradas e contadas na tela
de resultado.

## Configuração

Tudo é lido de variáveis de ambiente; nenhuma é obrigatória em desenvolvimento.

| Variável | Para que serve | Padrão |
|---|---|---|
| `BIDHU_DEBUG` | `0` desliga o modo de depuração | `1` |
| `BIDHU_SECRET_KEY` | chave do Django (obrigatória com `BIDHU_DEBUG=0`) | aleatória |
| `BIDHU_ALLOWED_HOSTS` | domínios aceitos, separados por vírgula | vazio |
| `BIDHU_MAX_SEP_ARCSEC` | separação máxima de um par, em segundos de arco | `60` |
| `BIDHU_SDSS_SQL_URL` | serviço de consulta SQL do SkyServer | DR18 |
| `BIDHU_SDSS_IMG_URL` | serviço de recorte de imagem do SkyServer | DR18 |
| `BIDHU_EMAIL_HOST_USER`, `BIDHU_EMAIL_HOST_PASSWORD`, `BIDHU_CONTACT_EMAIL` | envio do formulário de contato | console |

## Como funciona

- `core/astro.py`: separação angular pela forma de haversine da lei dos
  cossenos esférica, e busca de pares com árvore k-d sobre vetores unitários
  (custo n log n em vez de n²).
- `core/services.py`: leitura do catálogo, gravação em lote e detecção de
  pares sobre todo o banco.
- `core/sdss.py`: consulta ao SkyServer.
- `core/views.py` e `templates/`: a interface web.

## Testes

```bash
python manage.py test
```

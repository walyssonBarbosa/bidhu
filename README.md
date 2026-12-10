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

CSV com uma galáxia por linha. As três primeiras colunas são `objID,ra,dec`
(`ra` e `dec` em graus), a menos que o cabeçalho as nomeie em outra posição.
A linha `#Table1` do SkyServer, linhas em branco e colunas desconhecidas são
aceitas. Linhas inválidas ou repetidas são ignoradas e contadas na tela de
resultado.

Colunas opcionais, reconhecidas pelo nome no cabeçalho:

| Cabeçalho | Significado | Para que serve |
|---|---|---|
| `petroRad_r` (ou `radius`) | raio angular, em segundos de arco | critério proporcional ao tamanho |
| `r`, `g` ou `mag` | magnitude aparente | filtro por diferença de brilho |
| `parentID` | objeto-pai do SDSS | descarta pedaços da mesma galáxia |
| `z`, `zErr` | redshift espectroscópico | separação em kpc e diferença de velocidade |
| `photoz`, `photozErr` | redshift fotométrico | usado quando não há espectro |

Valores ausentes podem vir vazios, como `null` ou como -9999. Não use o nome
`z` para a magnitude na banda z: ele é lido como redshift.

Consulta no SkyServer que traz todas as colunas (o resultado dela para
RA 150 a 152 e Dec 0 a 2, com r < 19, está em
`data/sdss_ra150-152_dec0-2.csv`):

```sql
SELECT g.objID, g.ra, g.dec, g.petroRad_r, g.r, g.parentID,
       s.z AS z, s.zErr AS zErr, p.z AS photoz, p.zErr AS photozErr
FROM Galaxy AS g
LEFT JOIN SpecObj AS s
       ON s.bestObjID = g.objID AND s.class = 'GALAXY' AND s.zWarning = 0
LEFT JOIN Photoz AS p ON p.objID = g.objID
WHERE g.clean = 1
  AND g.ra BETWEEN 150 AND 152 AND g.dec BETWEEN 0 AND 2
  AND g.r BETWEEN 14 AND 19
```

Reimportar um catálogo com novas colunas atualiza as galáxias já gravadas.

## Critérios de detecção

Em **Pairs → Check** escolhe-se como um par é definido. Cada execução
substitui a tabela de pares.

| Critério | Regra | Precisa de |
|---|---|---|
| Angular | separação ≤ limite fixo (padrão 60″, o método do TCC) | só `ra`, `dec` |
| Tamanho | separação ≤ fator × (raio 1 + raio 2) | `petroRad_r` |
| Físico | separação projetada ≤ 50 kpc e redshifts que não se contradizem | `z` ou `photoz` |

Filtros opcionais, em qualquer critério: limite de diferença de magnitude e
descarte de pares do mesmo `parentID`. O segundo vem desligado: o SDSS
costuma agrupar pares próximos reais sob o mesmo objeto-pai, e no campo de
teste o filtro eliminou dois dos três pares confirmados por espectro.

Raios acima de 40″ são ignorados: o SDSS grava valores fixos (43,76; 68,30;
106,7; 166,5) quando o raio de Petrosian falha.

Cada par recebe ainda, quando os dados permitem:

- **Separação projetada (kpc)** e **diferença de velocidade (km/s)**, com
  ΛCDM plano (H0 = 70, Ωm = 0,3). Redshifts abaixo de 0,005 não geram
  distância.
- **Status**: *físico* (dois redshifts espectroscópicos, Δv ≤ 500 km/s e
  separação dentro do limite), *projeção* (redshifts incompatíveis a mais de
  3σ), *compatível* (o resto dos que têm redshift) ou *sem redshift*.
- **Concordância de redshift**: de 0 a 1, uma gaussiana na diferença dos
  dois redshifts cuja largura soma as duas incertezas e a janela de
  velocidade. Vale 1 quando coincidem; serve para espectroscópico e
  fotométrico.
- **Acaso**: fração dos pares àquela separação que o alinhamento casual
  explica. É estimada deslocando cada galáxia em ascensão reta por 20 a 100
  raios de busca, o que desfaz os pares reais e preserva a densidade. A
  soma aparece no topo da tabela ("cerca de N dos M pares são esperados por
  acaso"). Supõe densidade aproximadamente uniforme nessa escala.

## Configuração

Tudo é lido de variáveis de ambiente; nenhuma é obrigatória em desenvolvimento.

| Variável | Para que serve | Padrão |
|---|---|---|
| `BIDHU_DEBUG` | `0` desliga o modo de depuração | `1` |
| `BIDHU_SECRET_KEY` | chave do Django (obrigatória com `BIDHU_DEBUG=0`) | aleatória |
| `BIDHU_ALLOWED_HOSTS` | domínios aceitos, separados por vírgula | vazio |
| `BIDHU_MAX_SEP_ARCSEC` | separação angular padrão de um par, em segundos de arco | `60` |
| `BIDHU_SDSS_SQL_URL` | serviço de consulta SQL do SkyServer | DR18 |
| `BIDHU_SDSS_IMG_URL` | serviço de recorte de imagem do SkyServer | DR18 |
| `BIDHU_EMAIL_HOST_USER`, `BIDHU_EMAIL_HOST_PASSWORD`, `BIDHU_CONTACT_EMAIL` | envio do formulário de contato | console |

## Como funciona

- `core/astro.py`: separação angular pela forma de haversine da lei dos
  cossenos esférica, e busca de pares com árvore k-d sobre vetores unitários
  (custo n log n em vez de n²).
- `core/cosmology.py`: distância de diâmetro angular e diferença de velocidade.
- `core/services.py`: leitura do catálogo, gravação em lote, critérios de
  detecção e anotações de cada par.
- `core/sdss.py`: consulta ao SkyServer.
- `core/views.py` e `templates/`: a interface web.

## Testes

```bash
python manage.py test
```

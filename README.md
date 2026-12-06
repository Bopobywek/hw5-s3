# Домашнее задание 5

Автор: Нечесов Андрей  

## 1. REST API  

Код api лежит в файле [`api.py`](api.py)  

Запуск  
```bash 
export AWS_ACCESS_KEY_ID=minioadmin 
export AWS_SECRET_ACCESS_KEY=minioadmin   

pip install -r requirements.txt
python3 -m uvicorn api:app --host 0.0.0.0 --port 8000
```

![](static/img/00_run_api.png)

### Проверка

```
docker compose run --rm helper check api
```

![](static/img/01_api.png)


## 2. Структура и метаданные

```
docker compose cp ./static/contract.pdf worker:/tmp/contract.pdf

docker compose exec worker mc cp \
  --attr 'Content-Type=application/pdf;X-Amz-Meta-Owner=user-12345;X-Amz-Meta-Filename=contract.pdf' \
  --tags 'type=original&visibility=private' \
  /tmp/contract.pdf \
  local/docvault/docs/user-12345/originals/contract.pdf

echo 'DocVault public example' | docker compose exec -T worker mc pipe local/docvault/public/example.txt
```


### Проверка
```
docker compose run --rm helper check structure
```

![](static/img/02a_structure.png)


## 3. Версионирование

```
docker compose exec worker mc version enable local/docvault

# выполняем 3 раза для загрузки версий  
# важно, что при загрузке одного и того же содержимого VersionId меняется
# а ETag остается тем же, так как хэш не меняется 

docker compose exec worker mc cp \
  --attr 'Content-Type=application/pdf;X-Amz-Meta-Owner=user-12345;X-Amz-Meta-Filename=contract.pdf' \
  --tags 'type=original&visibility=private' \
  /tmp/contract.pdf \
  local/docvault/docs/user-12345/originals/contract.pdf

docker compose exec worker mc rm local/docvault/docs/user-12345/originals/contract.pdf
```

### Проверка

```
docker compose run --rm helper check versioning
```

![](static/img/03_versioning.png)


## 4. Multipart

```
docker compose exec -T worker mc pipe \
  --part-size 5MiB \
  --attr 'Content-Type=application/pdf' \
  local/docvault/docs/user-12345/originals/big.pdf < ./static/big.pdf
```

### Проверка  
```
docker compose run --rm helper check multipart
```

![](static/img/04_multipart.png)


## 5. Presigned URL + policy

```
docker compose cp ./static/policy.json worker:/tmp/docvault-policy.json  

docker compose exec worker mc anonymous set-json /tmp/docvault-policy.json local/docvault
```

### Проверка
```
docker compose run --rm helper check access
```


```
docker compose exec worker mc share download --expire 1h local/docvault/docs/user-12345/originals/contract.pdf

curl --connect-to minio:9000:127.0.0.1:9000 -o /tmp/docvault-file -w "%{http_code}\n" '<Подписанная ссылка>'

curl --connect-to minio:9000:127.0.0.1:9000 -o /tmp/docvault-file -w "%{http_code}\n" 'http://minio:9000/docvault/docs/user-12345/originals/contract.pdf'
```

![](static/img/05_policy.png)

## 6. Lifecycle

```
docker compose exec -T worker mc ilm rule import local/docvault < static/lifecycle.json  

docker compose exec worker mc ilm rule ls local/docvault
```

### Проверка

```
docker compose run --rm helper check lifecycle
```

![](static/img/06_lifecycle.png)


## 7. События + конвертация

```
docker compose exec worker mc event list local/docvault

docker compose exec worker mc cp \
  --attr 'Content-Type=application/pdf;X-Amz-Meta-Owner=user-12345;X-Amz-Meta-Filename=contract.pdf' \
  --tags 'type=original&visibility=private' \
  /tmp/contract.pdf \
  local/docvault/docs/user-12345/originals/contract.pdf

docker compose exec worker mc stat "local/docvault/docs/user-12345/converted/text/contract.txt"
```

### Проверка
```
docker compose run --rm helper check events
```

![](static/img/07_events.png)  
![](static/img/07a_events.png)


## 8. Отказоустойчивость 

```
docker compose run --rm helper erasure
docker compose run --rm helper check resilience
```

![](static/img/08a_resilience.png)

![](static/img/08b_resilience.png)

## 9. Analytics + S3 Select 

```
curl -X POST -H 'X-API-Key: user-12345' http://localhost:8000/api/v1/analytics/rebuild
```

### Проверка  

```
docker compose run --rm helper check select
```

![](static/img/09_select.png)


## Финальная проверка
В helper check all секции structure и versioning конфликтуют, поэтому получается, что проходит только 1 из 2х тестов  

```
=== 2. Структура и метаданные ===
[FAIL] docs/user-12345/originals/contract.pdf не найден

=== 3. Версионирование ===
[OK]   версионирование включено
[OK]   5 версий (≥3)
[OK]   delete marker есть
[OK]   restore by versionId: объект снова доступен
```

Заметил, что helper после versioning удаляет маркер и обмен секций местами помог 
```
=== 3. Версионирование ===
[OK]   версионирование включено
[OK]   5 версий (≥3)
[OK]   delete marker есть
[OK]   restore by versionId: объект снова доступен

=== 2. Структура и метаданные ===
[OK]   docs/user-12345/originals/contract.pdf существует
```

```  
# Чтобы прошел п. 2
docker compose exec worker mc rm local/docvault/docs/user-12345/originals/contract.pdf

docker compose run --rm helper check all
```

![](static/img/10_all.png)
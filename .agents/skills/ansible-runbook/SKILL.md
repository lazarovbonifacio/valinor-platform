---
name: ansible-runbook
description: Converte qualquer ação manual de terminal em host/VM (SSH, instalação, ajuste de serviço) em playbook Ansible idempotente e registro de runbook no README. Use ao instalar, configurar ou corrigir algo em um host.
---

# Ansible Runbook (zero ações órfãs)

## Passos
1. Liste as ações feitas ou a fazer no host.
2. Escreva um playbook idempotente baseado em [references/ansible-runbook-template.yml](./references/ansible-runbook-template.yml), usando módulos `ansible.builtin.*` e evitando `shell`/`command` quando houver módulo.
3. Forneça um smoke test de validação.
4. Registre no `README.md` do projeto: serviço, versão, porta e regras de firewall.

## Exemplo (node-exporter em VM de banco)

```yaml
# playbooks/install-node-exporter.yml
---
- name: Instalar e configurar Node Exporter
  hosts: db_servers
  become: true
  tasks:
    - name: Criar usuario de sistema sem shell
      ansible.builtin.user:
        name: node_exporter
        shell: /usr/sbin/nologin
        system: true

    - name: Baixar binario oficial
      ansible.builtin.get_url:
        url: "https://github.com/prometheus/node_exporter/releases/download/v1.7.0/node_exporter-1.7.0.linux-amd64.tar.gz"
        dest: "/tmp/node_exporter.tar.gz"
        mode: "0644"

    - name: Extrair binario em /usr/local/bin
      ansible.builtin.unarchive:
        src: "/tmp/node_exporter.tar.gz"
        dest: "/usr/local/bin/"
        extra_opts: ["--strip-components=1", "--wildcards", "*/node_exporter"]
        remote_src: true
        owner: node_exporter
        group: node_exporter

    - name: Subir servico no systemd
      ansible.builtin.systemd:
        name: node_exporter
        state: started
        enabled: true
```

```bash
curl -sf http://127.0.0.1:9100/metrics | head -n 5
```

```markdown
- Serviço: Node Exporter v1.7.0 na porta TCP 9100.
- Firewall: 9100/TCP liberada apenas para a sub-rede do Prometheus.
```

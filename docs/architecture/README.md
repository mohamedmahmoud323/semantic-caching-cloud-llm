# AWS architecture diagram (final)

![SemCache AWS architecture](AWS_Architecture.png)

| File | Use |
|---|---|
| `AWS_Architecture.drawio` | Editable source (open at https://app.diagrams.net, official AWS icon library) |
| `AWS_Architecture.svg` | Vector export (web, slides) |
| `AWS_Architecture.png` | High-resolution export (report, presentation) |
| `AWS_Architecture.pdf` | Single-page vector PDF |

The diagram shows the **verified serving architecture** that was deployed and tested in `eu-north-1` (Stockholm), plus the
container, Lambda and CloudFormation parts of the research pipeline. The serving stack (NAT gateway, load balancer, Auto
Scaling group, instances) is created on demand for tests and deleted afterwards, so it is not running now; the base stack
(VPC, S3 bucket, IAM, ECR, ECS, Lambda) persists. The CloudFormation templates in `deploy/cfn/` remain the authoritative
description of what is deployed.

Points the diagram makes explicit:

* **Each EC2 instance has its own local cache** (SQLite + FAISS); there is no shared or distributed cache.
* **Load balancer access:** in the verified runs the base-stack parameter `AllowedCidr` limited inbound port 80 to one
  authorized client address (a single /32). The address is intentionally not shown. The template default is `0.0.0.0/0`;
  set `AllowedCidr` before every demo.
* **HTTP only:** the listener is plain HTTP on port 80 protected by an API token. This is the academic demonstration
  configuration, not production-grade; a production system would terminate HTTPS (TLS) at the load balancer.
* **Admission control, ALB idle timeout 600 s and the 30 % CPU scaling target** are the final verified settings.
* The diagram contains no account identifiers, bucket names, tokens or IP addresses other than the VPC and subnet CIDR ranges.

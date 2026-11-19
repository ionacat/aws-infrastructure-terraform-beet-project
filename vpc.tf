# Documentation-only draft. Do not apply to the running project.
resource "aws_vpc" "beet" {
  cidr_block           = "10.80.0.0/16"
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = "beet-project-vpc", Project = "Beet" }
}
resource "aws_subnet" "public" {
  vpc_id            = aws_vpc.beet.id
  cidr_block        = "10.80.1.0/24"
  availability_zone = "ap-northeast-2a"
  tags              = { Name = "beet-public-subnet", Project = "Beet" }
}
resource "aws_subnet" "private" {
  vpc_id            = aws_vpc.beet.id
  cidr_block        = "10.80.2.0/24"
  availability_zone = "ap-northeast-2a"
  tags              = { Name = "beet-private-subnet", Project = "Beet" }
}

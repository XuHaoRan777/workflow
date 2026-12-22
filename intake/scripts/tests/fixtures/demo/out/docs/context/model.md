# 共享模型

> 目标模型。按实体、字段、枚举和错误码逐项对账，已实现部分引用正式规格的数据契约和代码，保留尚未实现的设计。区分持久化状态与对外展示状态。

## 实体

### reader 读者

| 字段 | 类型 | 必填 | 说明 | 出处 |
| --- | --- | --- | --- | --- |
| id | string | 是 | 主键 | D-006 |
| phone | string(20) | 是 | 手机号，用于身份核验和另行授权的取书短信 | D-010、R-LOAN-07 |
| created_at | datetime | 是 | 创建时间 | D-006 |

### book 图书

| 字段 | 类型 | 必填 | 说明 | 出处 |
| --- | --- | --- | --- | --- |
| id | string | 是 | 主键 | D-006 |
| title | string(200) | 是 | 书名 | R-LOAN-06 |
| available | int | 是 | 可借库存，不小于 0 | R-LOAN-02 |
| created_at | datetime | 是 | 创建时间 | D-006 |

### loan 借阅单

| 字段 | 类型 | 必填 | 说明 | 出处 |
| --- | --- | --- | --- | --- |
| id | string | 是 | 主键 | D-006 |
| reader_id | ref:reader | 是 | 借书的读者 | R-LOAN-01 |
| book_id | ref:book | 是 | 借的图书 | R-LOAN-02 |
| status | enum:LoanStatus | 是 | 当前状态 | R-LOAN-01 |
| reserved_at | datetime | 是 | 预约时间，算 48 小时用 | R-LOAN-03 |
| created_at | datetime | 是 | 创建时间 | D-006 |

## 枚举

### LoanStatus

| 值 | 含义 | 出处 |
| --- | --- | --- |
| RESERVED | 待取书 | R-LOAN-03 |
| BORROWED | 借阅中 | R-LOAN-04 |
| RETURNED | 已归还 | R-LOAN-04 |
| CANCELLED | 已取消 | R-LOAN-05 |

## 错误码

| 码 | 含义 | 出处 |
| --- | --- | --- |
| LOAN_LIMIT | 未结束的借阅单已达 3 张 | R-LOAN-01 |
| BOOK_UNAVAILABLE | 可借库存为 0 | R-LOAN-02 |
| FORBIDDEN | 当前角色不能做这个动作 | R-LOAN-04 |
| LOAN_STATE_INVALID | 借阅单当前状态不允许这个动作 | R-LOAN-05 |

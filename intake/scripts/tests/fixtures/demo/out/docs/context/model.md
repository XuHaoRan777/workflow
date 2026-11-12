# 共享模型

> 立项产出的目标模型：规则里出现的全部业务实体、它们的枚举和错误码。项目骨架单元实现后，以代码和 `docs/specs/`「数据契约」为准，那时删除本文件。

## 实体

### reader 读者

| 字段 | 类型 | 必填 | 说明 | 出处 |
| --- | --- | --- | --- | --- |
| id | string | 是 | 主键 | D-006 |
| phone | string(20) | 是 | 手机号，接收取书短信 | R-LOAN-07 |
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
| status | enum:LoanStatus | 是 | 当前状态 | S-LOAN-01 |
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
| LOAN_LIMIT | 未结束的借阅单已达 3 张 | S-LOAN-02 |
| BOOK_UNAVAILABLE | 可借库存为 0 | S-LOAN-03 |
| FORBIDDEN | 当前角色不能做这个动作 | S-LOAN-06 |
| LOAN_STATE_INVALID | 借阅单当前状态不允许这个动作 | S-LOAN-07 |

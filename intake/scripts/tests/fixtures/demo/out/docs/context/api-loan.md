# 借阅 接口

> 立项产出的目标契约。实现后以代码为准；单元归档时写进 `docs/specs/`，那时删除对应小节。

## 预约图书

- 方法与路径：`POST /loans`
- 角色：读者
- 出处：S-LOAN-01、S-LOAN-02、S-LOAN-03

请求

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| book_id | ref:book | 是 | 要预约的图书 |

响应

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | string | 新借阅单的主键 |
| status | enum:LoanStatus | 恒为 `RESERVED` |

错误

| 码 | 何时 |
| --- | --- |
| LOAN_LIMIT | 读者未结束的借阅单已有 3 张 |
| BOOK_UNAVAILABLE | 图书可借库存为 0 |

## 取消预约

- 方法与路径：`POST /loans/{id}/cancel`
- 角色：读者(本人)
- 出处：S-LOAN-04、S-LOAN-07

请求

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| id | ref:loan | 是 | 路径参数 |

响应

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| status | enum:LoanStatus | 恒为 `CANCELLED` |

错误

| 码 | 何时 |
| --- | --- |
| FORBIDDEN | 借阅单不是本人的 |
| LOAN_STATE_INVALID | 借阅单不是待取书 |

## 上架图书

- 方法与路径：`POST /books`
- 角色：管理员
- 出处：S-LOAN-09

请求

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| title | string(200) | 是 | 书名 |
| available | int | 是 | 可借库存，不小于 0 |

响应

| 字段 | 类型 | 说明 |
| --- | --- | --- |
| id | string | 新图书的主键 |

错误

| 码 | 何时 |
| --- | --- |
| FORBIDDEN | 调用者不是管理员 |

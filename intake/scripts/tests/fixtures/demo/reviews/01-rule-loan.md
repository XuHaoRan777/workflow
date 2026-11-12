# 规则评审：loan

- 输入：out/docs/context/rules-loan.md、scenarios-loan.md、matrix.md
- 发现：2

1. 缺口：R-LOAN-02 没说可借库存为 0 时预约的结果。例：《活着》库存 0，读者甲预约。可能是失败，也可能是排队。
2. 推不出：读者取消预约后库存是否加回。例：《三体》库存 1，甲的待取书借阅单被取消，库存是 1 还是 2。

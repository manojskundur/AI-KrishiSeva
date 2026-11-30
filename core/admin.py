from django.contrib import admin

from .models import (
    Bid,
    CropListing,
    EquipmentItem,
    EquipmentOrder,
    FarmerWithdrawal,
    MarketPriceRecord,
    RewardPointLedger,
    Transaction,
    User,
    Wallet,
    WalletTransaction,
)

admin.site.register(User)
admin.site.register(CropListing)
admin.site.register(Bid)
admin.site.register(Transaction)
admin.site.register(FarmerWithdrawal)
admin.site.register(Wallet)
admin.site.register(WalletTransaction)
admin.site.register(RewardPointLedger)
admin.site.register(EquipmentItem)
admin.site.register(EquipmentOrder)
admin.site.register(MarketPriceRecord)

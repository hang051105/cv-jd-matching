from app.models.language_conversion import LanguageConversionTable


class LanguageConversionRepository:
    async def get_version(self, version: str) -> LanguageConversionTable | None:
        return await LanguageConversionTable.find_one({"version": version})



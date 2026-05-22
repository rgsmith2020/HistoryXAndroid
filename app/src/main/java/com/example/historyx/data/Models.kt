package com.example.historyx.data

import kotlinx.serialization.Serializable

@Serializable
data class OnThisDayResponse(
    val events: List<HistoryEvent> = emptyList()
)

@Serializable
data class HistoryEvent(
    val text: String,
    val year: Int,
    val pages: List<WikiPage> = emptyList()
)

@Serializable
data class WikiPage(
    val title: String,
    val thumbnail: Thumbnail? = null,
    val extract: String? = null,
    val content_urls: ContentUrls? = null
)

@Serializable
data class Thumbnail(
    val source: String,
    val width: Int,
    val height: Int
)

@Serializable
data class ContentUrls(
    val desktop: PageUrl? = null,
    val mobile: PageUrl? = null
)

@Serializable
data class PageUrl(
    val page: String,
    val edit: String? = null,
    val talk: String? = null
)
